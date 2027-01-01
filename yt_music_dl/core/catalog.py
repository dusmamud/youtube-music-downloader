"""Resolve YouTube video IDs to song credits and release images, never video frames."""

import re
import unicodedata
from collections.abc import Iterator
from functools import partial
from typing import Any
from urllib.parse import urlsplit

import requests
from ytmusicapi import YTMusic

from yt_music_dl.utils.system import log_warning

_VIDEO = re.compile(
    r"[(\[]\s*(?:(?:official|unexpected)\s+)?(?:music video|lyric[s]? video|"
    r"visual(?:izer| art) video|official audio|official video|clip[- ]officiel|"
    r"official lyrics|prod\.?\s+by|prod\.)[^)\]]*[)\]]"
    r"|\s+prod\.\s+by\s+.*$",
    re.I,
)
_FEAT = re.compile(r"(?:\s+|^)[(\[]?(?:ft|feat|featuring)\.?\s+([^()\[\]]+)[)\]]?", re.I)


def _key(text: str) -> str:
    """Normalize a credit or title for case-insensitive alphanumeric comparison."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if c.isalnum())


def _credits(names: list[str]) -> str:
    """Join distinct artist names in their original order."""
    unique = {}
    for name in names:
        if name.strip():
            unique.setdefault(_key(name), name.strip())
    return ", ".join(unique.values())


def clean_video(artist: str, title: str) -> tuple[str, str]:
    """Remove video boilerplate while retaining version names and featured artists."""
    text = _VIDEO.sub(" ", title).strip()
    parts = re.split(r"\s+[-–—]\s+", text, maxsplit=1)
    if len(parts) == 2:
        lead = re.split(r"\s+(?:x|&|feat\.?|ft\.?)\s+|,\s*", parts[0], flags=re.I)[0]
        if (
            _key(lead) == _key(artist.split(",")[0])
            or artist == "Unknown Artist"
            or (len(_key(lead)) >= 4 and _key(lead) in _key(artist))
        ):
            artist = re.sub(r"\s+(?:x|&|feat\.?|ft\.?)\s+", ", ", parts[0], flags=re.I)
            text = parts[1]
    artists = artist.split(", ")
    for guests in _FEAT.findall(text):
        artists.extend(re.split(r",\s*|\s+&\s+", guests))
    text = " ".join(_FEAT.sub(" ", text).split())
    return _credits(artists), text or title


def art_urls(info: dict[str, Any]) -> list[str]:
    """Accept only square music images from the catalog CDN."""
    urls = []
    for thumb in reversed(info.get("thumbnails") or []):
        url = thumb.get("url") or ""
        if thumb.get("width") != thumb.get("height"):
            continue
        if urlsplit(url).hostname not in {"lh3.googleusercontent.com", "yt3.googleusercontent.com"}:
            continue
        if url.startswith("https://"):
            urls.extend([re.sub(r"=w\d+-h\d+.*", "=w1200-h1200-l90-rj", url), url])
            break
    return list(dict.fromkeys(urls))


def _song_credits(item: dict[str, Any]) -> tuple[str, str]:
    """Extract artist and title from a catalog entry."""
    artists = _credits([a["name"] for a in item["artists"]])
    return clean_video(artists, item["title"])


def _match(video: dict[str, Any], songs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Choose the closest compatible album track by credits, title and runtime."""
    artist, title = _song_credits(video)
    ids = {a["id"] for a in video["artists"] if a.get("id")}
    matches = []
    length = 0
    for part in video.get("length", "").split(":"):
        length = length * 60 + int(part or 0)
    for song in songs:
        if song.get("videoType") != "MUSIC_VIDEO_TYPE_ATV" or not song.get("album"):
            continue
        singer, name = _song_credits(song)
        # An edition subtitle is acceptable only with identical credits and runtime.
        edition = re.sub(r"\s+\([^()]+\)$", "", name)
        if not _key(title) or (
            _key(name) != _key(title)
            and not (
                _key(edition) == _key(title)
                and _key(artist) == _key(singer)
                and abs(length - (song.get("duration_seconds") or 0)) <= 2
                and not re.search(
                    r"\b(remix|live|acoustic|instrumental|edit|version|cover|remaster\w*)\b",
                    name,
                    re.I,
                )
            )
        ):
            continue
        if re.search(r"\b(remix|rmx)\b", song["album"].get("name", ""), re.I) and not re.search(
            r"\b(remix|rmx)\b", title, re.I
        ):
            continue
        song_ids = {a["id"] for a in song["artists"] if a.get("id")}
        if ids and song_ids:
            if not ids.issubset(song_ids):
                continue
        elif _key(artist) != _key(singer):
            continue
        # Official music videos can contain intros, credits and cut scenes.
        delta = abs(length - (song.get("duration_seconds") or 0))
        if not length or delta > min(60, length * 0.26):
            continue
        matches.append((delta, song))
    return min(matches, key=lambda pair: pair[0])[1] if matches else None


_LENGTHS = {"extended", "original", "radio", "club", "edit", "mix", "version", "single", "album"}
_NOISE = {"official", "audio", "video", "visualiser", "visualizer", "lyric", "lyrics", "only", "hd"}
_REMIX = {"remix", "rmx", "rework", "bootleg", "flip", "mashup"}
_PERFORMANCE = {"live", "acoustic", "instrumental", "karaoke", "cover", "mixed", "slowed", "sped"}


def _names(text: str) -> set[str]:
    """Split artist collaborations into normalized names."""
    return {_key(n) for n in re.split(r",\s*|\s+(?:&|x|and|vs\.?)\s+", text, flags=re.I)} - {""}


def _song_parts(artist: str, title: str) -> tuple[set[str], str, frozenset[str]]:
    """Split a title into credited names, the bare song name and the words naming its version.

    Radio and extended cuts share a release image, so their length is not a version.
    """
    names = _names(artist)
    lead, dash, rest = title.partition(" - ")
    if dash and not re.search(r"[(\[]", lead):
        names |= _names(lead)
        title = rest
    base, *groups = re.split(r"[()\[\]]", title)
    version = set()
    if re.match(r"\s*live\s*(@|at|from|in)\b|\s*live\s*@", base, re.I):
        version.add("live")
    for group in groups:
        guests = re.match(r"\s*(?:feat|ft|featuring)\.?\s+(.+)", group, re.I)
        if guests:
            names |= _names(guests[1])
            continue
        words = set(re.findall(r"\w+", unicodedata.normalize("NFKC", group.casefold())))
        version |= words & _PERFORMANCE
        if words & (_REMIX | _LENGTHS):
            named = words - _REMIX - _LENGTHS - _NOISE
            version |= named or ({"remix"} if words & _REMIX else set())
    return names, _key(base), frozenset(version)


def _same_song(wanted: tuple, artist: str, title: str) -> bool:
    """Check that title, version and at least one credited artist agree."""
    names, base, version = _song_parts(artist, title)
    return bool(base) and base == wanted[1] and version == wanted[2] and bool(names & wanted[0])


class SongCatalog:
    """Use the exact video entry before searching the songs-only catalog for its release."""

    def __init__(self) -> None:
        """Start with an empty song cache and no connection."""
        self.client = None
        self.failures = 0
        self.cache = {}

    def resolve(self, info: dict[str, Any]) -> dict[str, Any]:
        """Merge cached release details into the original video information when available."""
        video_id = info.get("id") or ""
        if not re.fullmatch(r"[\w-]{11}", video_id, re.ASCII) or self.failures >= 3:
            return info
        if video_id not in self.cache:
            try:
                self.cache[video_id] = self._lookup(video_id)
                self.failures = 0
            except Exception as exc:
                self.failures += 1
                log_warning(
                    f"Song metadata unavailable ({type(exc).__name__}). Keeping local credits."
                )
                return info
        return {**info, **self.cache[video_id]}

    def _connect(self) -> YTMusic:
        """Lazily create a catalog client with bounded request timeouts."""
        if self.client is None:
            session = requests.Session()
            session.request = partial(session.request, timeout=(3, 8))
            self.client = YTMusic(requests_session=session)
        return self.client

    def fallback_art(self, artist: str, title: str, duration: float) -> Iterator[list[str]]:
        """Yield images for the same song on any release, then the artist's square portrait."""
        if not artist or artist == "Unknown Artist":
            return
        wanted = _song_parts(artist, title)
        words = re.sub(r"[()\[\]\"/]", " ", f"{artist.replace(',', ' ')} {title}").split()
        query = " ".join(w for w in words if _key(w) not in _NOISE)
        for search in (self._apple_releases, self._youtube_releases):
            try:
                ranked = search(query, wanted, duration)
            except Exception:
                continue  # One catalog being offline must not hide the other.
            if ranked:
                yield min(ranked, key=lambda pair: pair[0])[1]
        try:
            lead = artist.split(", ")[0]
            for item in self._connect().search(lead, filter="artists", limit=5):
                if _key(item.get("artist") or "") == _key(lead):
                    yield art_urls(item)
                    break
        except Exception:
            return

    @staticmethod
    def _apple_releases(query: str, wanted: tuple, duration: float) -> list[tuple]:
        """Rank eligible Apple releases by album title and duration."""
        response = requests.get(
            "https://itunes.apple.com/search",
            params={"term": query, "entity": "song", "limit": 25},
            timeout=(3, 8),
        )
        response.raise_for_status()
        ranked = []
        for item in response.json()["results"]:
            url = item.get("artworkUrl100") or ""
            album = item.get("collectionName") or ""
            if (
                re.fullmatch(r"https://[a-z0-9-]+\.mzstatic\.com/[^?#]+/100x100bb\.jpg", url)
                and not re.search(r"\bdj mix\b|karaoke|tribute", album, re.I)
                and _same_song(wanted, item.get("artistName") or "", item.get("trackName") or "")
            ):
                rank = (
                    not _key(album).startswith(wanted[1]),  # Prefer its own release.
                    abs(duration - (item.get("trackTimeMillis") or 0) / 1000),
                )
                urls = [url.replace("100x100bb", f"{size}x{size}bb") for size in (1200, 600)]
                ranked.append((rank, urls))
        return ranked

    def _youtube_releases(self, query: str, wanted: tuple, duration: float) -> list[tuple]:
        """Rank eligible YouTube Music releases by album title and duration."""
        ranked = []
        for item in self._connect().search(query, filter="songs", limit=10):
            album = (item.get("album") or {}).get("name") or ""
            artist = ", ".join(a["name"] for a in item.get("artists") or [])
            urls = art_urls(item)
            if (
                urls
                and not re.search(r"\bdj mix\b|karaoke|tribute", album, re.I)
                and _same_song(wanted, artist, item.get("title") or "")
            ):
                rank = (
                    not _key(album).startswith(wanted[1]),
                    abs(duration - (item.get("duration_seconds") or 0)),
                )
                ranked.append((rank, urls))
        return ranked

    def _lookup(self, video_id: str) -> dict[str, Any]:
        """Find a video's exact catalog entry and corresponding album track."""
        tracks = self._connect().get_watch_playlist(videoId=video_id, limit=1)["tracks"]
        video = next(t for t in tracks if t.get("videoId") == video_id)
        artist, title = _song_credits(video)
        song = video
        if video.get("videoType") != "MUSIC_VIDEO_TYPE_ATV":
            song = video.get("counterpart") or {}
            if song.get("videoType") != "MUSIC_VIDEO_TYPE_ATV":
                query = f"{artist.split(', ')[0]} {title}"
                songs = self.client.search(query, filter="songs", limit=8)
                song = _match(video, songs)
        result = {"artist": artist, "track": title, "thumbnails": []}
        if song:
            singer, name = _song_credits(song)
            result.update(
                artist=singer,
                track=name,
                album_artist=song["artists"][0]["name"],
                album=(song.get("album") or {}).get("name") or name,
                thumbnails=song.get("thumbnails") or song.get("thumbnail") or [],
            )
            if song.get("year"):
                result["release_year"] = song["year"]
        return result


def _artist_keys(text: str) -> set[str]:
    """Normalize each artist credited in an Apple catalog result."""
    return {_key(name) for name in re.split(r",\s*|\s+&\s+", text)}


def _rank_artwork(
    item: object, artist: str, title: str, plain: str, duration: float
) -> tuple[bool, float, str] | None:
    """Rank matching artwork by title spelling and runtime difference."""
    if not isinstance(item, dict) or not all(
        isinstance(item.get(key), str)
        for key in ("artistName", "trackName", "collectionName", "artworkUrl100")
    ):
        return None
    milliseconds = item.get("trackTimeMillis")
    if not isinstance(milliseconds, (int, float)) or milliseconds <= 0:
        return None
    singer, song = clean_video(item["artistName"], item["trackName"])
    if _artist_keys(singer) != _artist_keys(artist):
        return None
    delta = abs(duration - milliseconds / 1000)
    # Allow a terminal -iya/-ia transliteration only for a near-identical runtime.
    variant = _key(song) != _key(plain)
    if variant and re.sub("iya$", "ia", _key(plain)) != re.sub("iya$", "ia", _key(song)):
        return None
    if delta > (2 if variant or plain != title else min(30, duration * 0.16)):
        return None
    if re.search(
        r"\b(remix|rmx|karaoke|instrumental|live)\b", item["collectionName"], re.I
    ) and not re.search(r"\b(remix|rmx|karaoke|instrumental|live)\b", plain, re.I):
        return None
    url = item["artworkUrl100"]
    if re.fullmatch(r"https://[a-z0-9-]+\.mzstatic\.com/[^?#]+/100x100bb\.jpg", url):
        return variant, delta, url
    return None


def apple_art_urls(artist: str, title: str, duration: float) -> list[str]:
    """Search Apple's public song catalog for missing images only."""
    if not duration or duration < 1 or not artist or not title or artist == "Unknown Artist":
        return []
    # Live video titles sometimes include the performance year and cover credit.
    plain = re.sub(r"\s+Live \d{4}\s*\(Cover [^()]+\)$", "", title, flags=re.I)
    artist, plain = clean_video(artist, plain)
    query = f"{artist.replace(', ', ' ')} {plain}"
    try:
        response = requests.get(
            "https://itunes.apple.com/search",
            params={"term": query, "entity": "song", "limit": 15},
            timeout=(3, 8),
        )
        response.raise_for_status()
        results = response.json()["results"]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return []
    if not isinstance(results, list):
        return []

    matches = []
    for item in results:
        match = _rank_artwork(item, artist, title, plain, duration)
        if match:
            matches.append(match)
    if not matches:
        return []
    matches.sort()
    if len(matches) > 1 and matches[0][:2] == matches[1][:2] and matches[0][2] != matches[1][2]:
        return []
    url = matches[0][2]
    return [url.replace("100x100bb.jpg", size + "bb.jpg") for size in ("1200x1200", "600x600")]
