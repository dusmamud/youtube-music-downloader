"""Prepare files that Apple Music and iTunes can import, plus a portable playlist."""

import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import mutagen
from mutagen.mp4 import MP4, MP4Cover

from yt_music_dl.core.lyrics import embedded_lyrics
from yt_music_dl.core.metadata import embedded_cover
from yt_music_dl.core.playlist import source_id
from yt_music_dl.utils.formatters import playlist_folder_name

APPLE_FOLDER = "Apple Music"
NATIVE = {".mp3", ".m4a"}
_ATOMS = {
    "title": "©nam",
    "artist": "©ART",
    "albumartist": "aART",
    "album": "©alb",
    "date": "©day",
    "genre": "©gen",
}


def _convert(path: Path) -> Path:
    """FLAC becomes Apple Lossless, Opus becomes AAC. The original is never changed."""
    folder = path.parent / APPLE_FOLDER
    target = folder / f"{path.stem}.m4a"
    if (
        target.is_file()
        and target.stat().st_mtime_ns >= path.stat().st_mtime_ns
        and source_id(target) == source_id(path)
    ):
        return target
    codec = ["alac"] if path.suffix == ".flac" else ["aac", "-b:a", "256k"]
    folder.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=folder, prefix=".convert-") as staging:
        copy = Path(staging) / "track.m4a"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0"]
            + ["-map_metadata", "-1", "-c:a", *codec, str(copy)],
            check=True,
            capture_output=True,
            text=True,
            errors="replace",
        )
        tags = mutagen.File(path)
        mp4 = MP4(copy)
        for name, atom in _ATOMS.items():
            if tags.get(name):
                mp4[atom] = [tags[name][0]]
        number = tags.get("tracknumber", [""])[0].split("/")[0]
        if number.isdecimal():
            mp4["trkn"] = [(int(number), 0)]
        if tags.get("source"):
            mp4["----:com.apple.iTunes:SOURCE"] = [tags["source"][0].encode("utf-8")]
        lyrics = embedded_lyrics(path)
        if lyrics:
            mp4["©lyr"] = [lyrics]
        cover = embedded_cover(path)
        if cover:
            png = cover.startswith(b"\x89PNG")
            mp4["covr"] = [MP4Cover(cover, MP4Cover.FORMAT_PNG if png else MP4Cover.FORMAT_JPEG)]
        mp4.save()
        if abs(mp4.info.length - tags.info.length) > 1:
            raise ValueError(f"Conversion is incomplete: {path.name}")
        copy.replace(target)
    return target


def importable(paths: list[Path]) -> list[Path]:
    """Return the same songs in order, converting only what Apple cannot read."""
    with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        return list(pool.map(lambda p: p if p.suffix in NATIVE else _convert(p), paths))


def discard_copies(imported: dict[Path, Path | None]) -> None:
    """Drop a converted file only when the library plays its own separate copy of that song."""
    for path, location in imported.items():
        if path.parent.name != APPLE_FOLDER or not path.is_file():
            continue
        if location and location.is_file() and not location.samefile(path):
            path.unlink()
    for folder in {p.parent for p in imported if p.parent.name == APPLE_FOLDER}:
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()


def export_playlist(name: str, paths: list[Path]) -> Path:
    """Write a folder that can be moved to any computer and imported there."""
    if not paths:
        raise ValueError("The playlist has no songs")
    folder = paths[0].parent / APPLE_FOLDER
    folder.mkdir(exist_ok=True)
    lines = ["#EXTM3U"]
    for path in importable(paths):
        if path.parent != folder:
            target = folder / path.name
            if not target.exists() or target.stat().st_mtime_ns < path.stat().st_mtime_ns:
                target.unlink(missing_ok=True)
                try:
                    os.link(path, target)  # No extra disk space where links are supported.
                except OSError:
                    shutil.copy2(path, target)
            path = target
        audio = mutagen.File(path, easy=True)
        label = f"{audio.get('artist', [''])[0]} - {audio.get('title', [path.stem])[0]}"
        lines += [f"#EXTINF:{round(audio.info.length)},{' '.join(label.split())}", path.name]
    playlist = folder / f"{playlist_folder_name(name)}.m3u8"
    pending = playlist.with_suffix(".tmp")
    pending.write_text("\n".join(lines) + "\n", encoding="utf-8")
    pending.replace(playlist)
    return playlist
