import shutil
from dataclasses import dataclass
from io import BytesIO
from os import stat_result
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Dict, Optional

import mutagen
import requests
from PIL import Image

from yt_music_dl.core.catalog import SongCatalog, apple_art_urls, art_urls, clean_video
from yt_music_dl.core.playlist import source_id
from yt_music_dl.utils.system import log_info, log_warning


def track_identity(info: Dict[str, Any]) -> tuple[str, str]:
    """Use the same music credits for the filename and the embedded tags."""
    title = info.get("track") or info.get("title") or "Unknown Title"
    artist = (
        info.get("artist")
        or ", ".join(info.get("artists") or [])
        or info.get("creator")
        or (info.get("channel") or info.get("uploader") or "").removesuffix(" - Topic")
        or "Unknown Artist"
    )
    return (artist, title) if info.get("track") else clean_video(artist, title)


def get_square_cover_bytes(
    info: Dict[str, Any],
    temp_thumb_path: Optional[Path] = None,
    *,
    catalog: Optional[SongCatalog] = None,
) -> Optional[bytes]:
    """Use actual release images only. Never crop a video frame."""
    cover = _fetch_cover(art_urls(info))
    if cover or not info.get("duration"):
        return cover
    artist, title = track_identity(info)
    cover = _fetch_cover(apple_art_urls(artist, title, info["duration"]))
    if cover or not catalog:
        return cover
    # Only now accept another edition of the same song, then the artist's own picture.
    for urls in catalog.fallback_art(artist, title, info["duration"]):
        cover = _fetch_cover(urls)
        if cover:
            return cover
    return None


def _fetch_cover(urls: list[str]) -> Optional[bytes]:
    """Return the first usable square image as a JPEG."""
    for url in urls:
        try:
            response = requests.get(url, timeout=(3, 8), allow_redirects=False)
            if response.status_code != 200 or len(response.content) > 10_000_000:
                continue
            with Image.open(BytesIO(response.content)) as image:
                if image.width != image.height or image.width > 4096:
                    continue
                out = BytesIO()
                image.convert("RGB").save(out, format="JPEG", quality=95)
                return out.getvalue()
        except (requests.RequestException, OSError, ValueError, Image.DecompressionBombError):
            continue
    return None


def embedded_cover(path: Path) -> bytes:
    """Read the embedded front cover for verification and Music updates."""
    import base64

    from mutagen.flac import Picture

    audio = mutagen.File(path)
    if path.suffix == ".mp3":
        pictures = audio.tags.getall("APIC")
        # Music writes imported JPEGs as picture type 0 (Other).
        return next((p.data for kind in (3, 0) for p in pictures if p.type == kind), b"")
    if path.suffix == ".m4a":
        return bytes(audio.get("covr", [b""])[0])
    if path.suffix == ".flac":
        return next((p.data for p in audio.pictures if p.type == 3), b"")
    pictures = audio.get("metadata_block_picture")
    return Picture(base64.b64decode(pictures[0])).data if pictures else b""


def repair_metadata(
    paths: list[Path], playlist: str, catalog: SongCatalog, *, force: bool = False
) -> int:
    """Upgrade legacy playlist tags atomically, keeping source IDs, track order and lyrics."""
    updated = 0
    for path in paths:
        try:
            if _repair_track(path, playlist, catalog, force):
                updated += 1
        except (OSError, KeyError, ValueError, IndexError, mutagen.MutagenError) as exc:
            log_warning(f"Could not update song metadata: {exc}")
    if updated:
        log_info(f"Updated music tags on {updated} existing track(s).")
    return updated


def _repair_track(path: Path, playlist: str, catalog: SongCatalog, force: bool) -> bool:
    """Choose replacement tags only when the local copy needs a verified update."""
    video_id = source_id(path) if not path.is_symlink() else None
    if not video_id:
        return False
    stat = path.stat()
    audio = mutagen.File(path, easy=True)
    album = audio.get("album", [""])[0]
    previous = audio["artist"][0], audio["title"][0]
    old_cover = embedded_cover(path)
    if not force and old_cover and album and album != playlist:
        return False
    resolved = catalog.resolve({"id": video_id})
    # A release may have a different video ID and track number. Keep both
    # the source URL and the playlist position from the original file.
    info = {
        k: resolved[k]
        for k in ("track", "artist", "album", "album_artist", "release_year", "thumbnails")
        if k in resolved
    }
    if not info.get("track"):
        if old_cover:
            return False
        info = {
            "artist": previous[0],
            "track": previous[1],
            "album": album,
            "album_artist": audio.get("albumartist", [previous[0]])[0],
        }
    info["duration"] = audio.info.length
    cover = get_square_cover_bytes(info)
    if not cover and art_urls(info):
        return False  # CDN failure. Keep the original intact for the next retry.
    if not cover and old_cover and album != playlist:
        return False
    if (
        previous == track_identity(info)
        and old_cover == (cover or b"")
        and album == (info.get("album") or info["track"])
    ):
        return False
    info["genre"] = audio.get("genre", ["Music"])[0]
    info["repair"] = True
    return _replace_verified(path, stat, video_id, info, cover)


def _replace_verified(
    path: Path, stat: stat_result, video_id: str, info: dict[str, Any], cover: bytes | None
) -> bool:
    """Replace a track only after verifying the staged tags and the original file state."""
    with TemporaryDirectory(dir=path.parent, prefix=".tags-") as staging:
        copy = Path(staging) / ("track" + path.suffix)
        shutil.copy2(path, copy)
        if not apply_perfect_metadata(copy, info, cover):
            return False
        check = mutagen.File(copy, easy=True)
        if (
            source_id(copy) != video_id
            or embedded_cover(copy) != (cover or b"")
            or (check["artist"][0], check["title"][0]) != track_identity(info)
        ):
            raise ValueError("Tag verification failed")
        current = path.stat()
        if current.st_mtime_ns != stat.st_mtime_ns or stat.st_ino != current.st_ino:
            raise ValueError("Track changed during update")
        copy.replace(path)
    return True


@dataclass(frozen=True)
class _TrackTags:
    """Normalized fields shared by the format-specific metadata writers."""

    artist: str
    title: str
    album_artist: str
    album: str
    genre: str
    year: str | int | None
    number: str | int | None
    source_url: str | None
    repair: bool


def apply_perfect_metadata(
    audio_file: Path, info: Dict[str, Any], cover_bytes: Optional[bytes]
) -> bool:
    """
    Embeds clean, comprehensive metadata (Title, Artist, Album Artist, Album, Year, Genre)
    and 1:1 square cover art using Mutagen.
    Ensures MP3 is written in ID3v2.3 for full Windows Explorer & mobile player compatibility.
    """
    ext = audio_file.suffix.lower()
    artist, title = track_identity(info)
    album_artist = info.get("album_artist") or ", ".join(info.get("album_artists") or []) or artist
    album = info.get("album") or title
    date = info.get("release_date") or ""
    year = info.get("release_year") or date[:4]
    number = info.get("playlist_index") or info.get("track_number")
    source_url = info.get("webpage_url")
    genre = info.get("genre") or "Music"

    fields = _TrackTags(
        artist,
        title,
        album_artist,
        album,
        genre,
        year,
        number,
        source_url,
        bool(info.get("repair")),
    )
    try:
        if ext == ".mp3":
            _write_mp3(audio_file, fields, cover_bytes)
        elif ext == ".m4a":
            _write_m4a(audio_file, fields, cover_bytes)
        elif ext == ".flac":
            _write_flac(audio_file, fields, cover_bytes)
        elif ext in (".opus", ".ogg"):
            _write_opus(audio_file, fields, cover_bytes)
        else:
            return False
        return True

    except Exception as e:
        log_warning(f"Could not apply extended metadata: {e}")
        return False


def _write_mp3(audio_file: Path, fields: _TrackTags, cover_bytes: bytes | None) -> None:
    """Write ID3v2.3 tags and apply the cover replacement policy."""
    from mutagen.id3 import APIC, ID3, TALB, TCON, TDRC, TIT2, TPE1, TPE2, TRCK, WOAS

    try:
        tags = ID3(str(audio_file))
    except Exception:
        tags = ID3()

    # Clean noisy description/synopsis injected by yt-dlp
    if not fields.repair:
        tags.delall("COMM")
        tags.delall("TXXX")
    else:
        tags.delall("APIC:Cover")

    tags.add(TIT2(encoding=3, text=[fields.title]))
    tags.add(TPE1(encoding=3, text=[fields.artist]))  # Contributing Artist
    tags.add(TPE2(encoding=3, text=[fields.album_artist]))  # Album Artist (Windows Explorer column)
    tags.add(TALB(encoding=3, text=[fields.album]))
    tags.add(TCON(encoding=3, text=[fields.genre]))
    if fields.number:
        tags.add(TRCK(encoding=3, text=[str(fields.number)]))
    if fields.source_url:
        tags.add(WOAS(url=fields.source_url))
    if fields.year:
        tags.add(TDRC(encoding=3, text=[str(fields.year)]))

    if cover_bytes:
        tags.delall("APIC")
        tags.add(
            APIC(
                encoding=3,
                mime="image/jpeg",
                type=3,  # Cover (front)
                desc="Cover",
                data=cover_bytes,
            )
        )
    # ID3v2.3 standard is required for Windows Explorer to display artists properly
    tags.save(str(audio_file), v2_version=3)


def _write_m4a(audio_file: Path, fields: _TrackTags, cover_bytes: bytes | None) -> None:
    """Write MPEG-4 tags and apply the cover replacement policy."""
    from mutagen.mp4 import MP4, MP4Cover

    mp4 = MP4(str(audio_file))
    mp4["©nam"] = [fields.title]
    mp4["©ART"] = [fields.artist]
    mp4["aART"] = [fields.album_artist]  # Album Artist
    mp4["©alb"] = [fields.album]
    mp4["©gen"] = [fields.genre]
    if fields.number:
        mp4["trkn"] = [(int(fields.number), 0)]
    if fields.source_url:
        mp4["----:com.apple.iTunes:SOURCE"] = [fields.source_url.encode("utf-8")]
    if fields.year:
        mp4["©day"] = [str(fields.year)]
    if fields.repair:
        mp4.pop("covr", None)
    if cover_bytes:
        mp4["covr"] = [MP4Cover(cover_bytes, imageformat=MP4Cover.FORMAT_JPEG)]
    # Clean descriptions
    if "desc" in mp4:
        del mp4["desc"]
    if "ldes" in mp4:
        del mp4["ldes"]
    mp4.save()


def _write_flac(audio_file: Path, fields: _TrackTags, cover_bytes: bytes | None) -> None:
    """Write FLAC tags and apply the cover replacement policy."""
    from mutagen.flac import FLAC, Picture

    flac = FLAC(str(audio_file))
    _write_comments(flac, fields)
    if fields.repair:
        flac.clear_pictures()
    if cover_bytes:
        pic = Picture()
        pic.type = 3
        pic.mime = "image/jpeg"
        pic.desc = "Cover"
        pic.data = cover_bytes
        flac.clear_pictures()
        flac.add_picture(pic)
    flac.save()


def _write_opus(audio_file: Path, fields: _TrackTags, cover_bytes: bytes | None) -> None:
    """Write Opus tags and apply the cover replacement policy."""
    import base64

    from mutagen.flac import Picture
    from mutagen.oggopus import OggOpus

    opus = OggOpus(str(audio_file))
    _write_comments(opus, fields)
    if cover_bytes:
        pic = Picture()
        pic.type = 3
        pic.mime = "image/jpeg"
        pic.desc = "Cover"
        pic.data = cover_bytes
        opus["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
    elif fields.repair:
        opus.pop("metadata_block_picture", None)
    opus.save()


def _write_comments(audio: mutagen.FileType, fields: _TrackTags) -> None:
    """Set the Vorbis comments shared by FLAC and Opus files."""
    audio["title"] = [fields.title]
    audio["artist"] = [fields.artist]
    audio["albumartist"] = [fields.album_artist]
    audio["album"] = [fields.album]
    audio["genre"] = [fields.genre]
    if fields.number:
        audio["tracknumber"] = [str(fields.number)]
    if fields.source_url:
        audio["source"] = [fields.source_url]
    if fields.year:
        audio["date"] = [str(fields.year)]


def cleanup_dangling_thumbnails(base_path: Path) -> None:
    """Removes standalone thumbnail files left after extraction."""
    for ext in [".jpg", ".jpeg", ".png", ".webp"]:
        thumb = base_path.with_suffix(ext)
        if thumb.exists() and thumb.is_file():
            try:
                thumb.unlink(missing_ok=True)
            except Exception:
                pass
