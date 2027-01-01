"""Fill missing plain-text lyric tags without replacing existing user edits."""

import re
import shutil
import time
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import mutagen
import requests
from mutagen.id3 import USLT
from rich.markup import escape

from yt_music_dl.utils.system import log_info, log_warning
from yt_music_dl.version import __version__


def _normalize(text: str) -> str:
    """Normalize Unicode, case and whitespace for lyric lookups."""
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def _plain(text: str) -> str:
    """Strip timing markers and metadata from synchronized text."""
    lines = []
    for line in text.splitlines():
        if re.match(r"^\[(?:ar|ti|al|by|offset|length|re|ve):", line, re.I):
            continue
        lines.append(re.sub(r"^(?:\[\d+:\d+(?:[.:]\d+)?\]\s*)+", "", line))
    return "\n".join(lines).replace("\x00", "").strip()


def match_lyrics(
    records: list[dict[str, Any]], title: str, artist: str, album: str, duration: float
) -> str:
    """Require matching credits and runtime. Reject conflicting versions."""
    matches = set()
    album_matches = set()
    for item in records:
        if not isinstance(item, dict) or item.get("instrumental"):
            continue
        if not all(isinstance(item.get(k), str) for k in ("trackName", "artistName")):
            continue
        if _normalize(item["trackName"]) != _normalize(title):
            continue
        if _normalize(item["artistName"]) != _normalize(artist):
            continue
        length = item.get("duration")
        if not isinstance(length, (float, int)) or abs(length - duration) > 2:
            continue
        text = item.get("plainLyrics") or item.get("syncedLyrics")
        if not isinstance(text, str) or len(text) > 100_000:
            continue
        lyrics = _plain(text)
        if not lyrics:
            continue
        matches.add(lyrics)
        if album and _normalize(str(item.get("albumName"))) == _normalize(album):
            album_matches.add(lyrics)
    candidates = album_matches or matches
    return next(iter(candidates)) if len(candidates) == 1 else ""


def embedded_lyrics(path: Path) -> str:
    """Read the first nonempty lyric tag from a local file."""
    audio = mutagen.File(path)
    if audio is None or not audio.tags:
        return ""
    if path.suffix == ".mp3":
        return next((frame.text for frame in audio.tags.getall("USLT") if frame.text.strip()), "")
    key = "©lyr" if path.suffix == ".m4a" else "lyrics"
    return next((text for text in audio.get(key, []) if text.strip()), "")


def _save(path: Path, lyrics: str) -> None:
    # Never edit the sole copy in place. Keep the original on tagging or verification failure.
    """Verify new lyric tags on a temporary copy before replacing the original."""
    original = path.stat()
    with TemporaryDirectory(dir=path.parent, prefix=".lyrics-") as staging:
        copy = Path(staging) / ("track" + path.suffix)
        shutil.copy2(path, copy)
        audio = mutagen.File(copy)
        if path.suffix == ".mp3":
            audio.tags.add(USLT(encoding=1, lang="und", desc="", text=lyrics))
            audio.save(v2_version=3)
        else:
            audio["©lyr" if path.suffix == ".m4a" else "lyrics"] = [lyrics]
            audio.save()
        if embedded_lyrics(copy) != lyrics:
            raise ValueError("Lyrics verification failed")
        current = path.stat()
        if current.st_mtime_ns != original.st_mtime_ns or current.st_ino != original.st_ino:
            raise ValueError("Track changed during update")
        copy.replace(path)


def _request_lyrics(
    session: requests.Session, title: str, artist: str, album: str, duration: float
) -> str | None:
    """Return matching text, an empty result, or None to stop after a rate limit."""
    response = session.get(
        "https://lrclib.net/api/search",
        params={"track_name": title, "artist_name": artist},
        timeout=(3, 6),
    )
    if response.status_code == 429:
        log_warning("Lyrics service rate limit reached. Retry later.")
        return None
    response.raise_for_status()
    records = response.json()
    if not isinstance(records, list):
        raise ValueError("Invalid lyrics search response")
    return match_lyrics(records, title, artist, album, duration)


def fill_missing_lyrics(paths: list[Path]) -> int:
    """Update local tracks once per signature. A lookup failure never retries the audio."""
    updated = 0
    missing = 0
    failures = 0
    cache = {}
    with requests.Session() as session:
        session.headers["User-Agent"] = (
            f"dus-yt-music-dl/{__version__} (https://github.com/dusmamud/youtube-music-downloader)"
        )
        for path in dict.fromkeys(paths):
            try:
                if path.is_symlink() or embedded_lyrics(path):
                    continue
                audio = mutagen.File(path, easy=True)
                title, artist = audio["title"][0], audio["artist"][0]
                album = audio.get("album", [""])[0]
                signature = (title, artist, album, round(audio.info.length))
                if signature not in cache:
                    if failures >= 3:
                        missing += 1
                        continue
                    if cache or failures:
                        time.sleep(0.3)
                    lyrics = _request_lyrics(session, title, artist, album, audio.info.length)
                    if lyrics is None:
                        break
                    cache[signature] = lyrics
                if cache[signature]:
                    _save(path, cache[signature])
                    updated += 1
                else:
                    missing += 1
            except requests.RequestException:
                failures += 1
                log_warning(f"Lyrics lookup failed for {escape(path.name)}.")
            except (OSError, ValueError, TypeError, KeyError, IndexError, mutagen.MutagenError):
                missing += 1
                log_warning(f"Could not update lyrics for {escape(path.name)}.")
    log_info(f"Lyrics added to {updated} file(s). Unavailable or skipped: {missing + failures}.")
    return updated
