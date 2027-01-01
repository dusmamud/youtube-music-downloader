"""Index finished playlist files by their embedded YouTube source, not their order."""

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Mapping
from urllib.parse import parse_qs, urlsplit

import mutagen

from yt_music_dl.utils.formatters import playlist_folder_name


def source_id(path: Path) -> str | None:
    """Read tags written by both the current and previous playlist downloader."""
    try:
        audio = mutagen.File(path)
        if not audio or audio.info.length <= 0:
            return None
        if path.suffix == ".mp3":
            source = str(audio.get("WOAS") or audio["TXXX:purl"])
        elif path.suffix == ".m4a":
            source = audio["----:com.apple.iTunes:SOURCE"][0].decode("utf-8")
        else:
            source = audio["source"][0]
        url = urlsplit(source)
        if url.hostname == "youtu.be":
            return url.path.strip("/")
        if url.hostname in {"youtube.com", "www.youtube.com", "music.youtube.com", "m.youtube.com"}:
            return parse_qs(url.query).get("v", [None])[0]
    except (KeyError, IndexError, ValueError, OSError, mutagen.MutagenError):
        pass
    return None


def quality_label(quality: str) -> str:
    """Normalize a bitrate for use as a filename suffix and index key."""
    bitrate = quality.lower().removesuffix("kbps").removesuffix("k")
    return f"{bitrate}kbps" if bitrate else ""


class PlaylistIndexError(ValueError):
    """A local index cannot safely identify the destination folder."""


class PlaylistFiles:
    """Track playlist bindings, existing files and selections for one request."""

    def __init__(self, root: Path, audio_format: str, qualities: list[str]) -> None:
        """Initialize the playlist index location and requested qualities."""
        self.root = root
        self.audio_format = audio_format
        self.qualities = [quality_label(q) for q in qualities]
        self.existing = {}
        self.selected = {}
        self.skipped = set()
        self.audio_files: set[Path] = set()
        self.title = None
        self.folder = None
        self.playlist_id = None
        self.index_path = root / ".yt-music-playlists.json"
        self.index = {}
        self.binding = {}

    def _bind(self, info: Mapping[str, Any]) -> None:
        """Resolve the playlist once, before yt-dlp requests the first song."""
        self.playlist_id = info.get("playlist_id")
        self.title = (
            info.get("playlist_title") or info.get("playlist") or self.playlist_id or "Playlist"
        )
        folder_name = playlist_folder_name(self.title)
        if self.playlist_id:
            if self.index_path.is_symlink():
                raise PlaylistIndexError("Refusing to follow a symlink for the playlist index")
            if self.index_path.exists():
                try:
                    self.index = json.loads(self.index_path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:
                    raise PlaylistIndexError(
                        f"Could not read {self.index_path.name}: {exc}"
                    ) from exc
                if not isinstance(self.index, dict) or not all(
                    isinstance(item, dict)
                    and isinstance(item.get("folder"), str)
                    and all(isinstance(value, str) for value in item.values())
                    for item in self.index.values()
                ):
                    raise PlaylistIndexError(
                        "Invalid playlist index. Check the saved folder mappings."
                    )
            self.binding = self.index.get(self.playlist_id, {})
            if self.binding:
                folder_name = self.binding["folder"]
                if (
                    not folder_name
                    or folder_name in (".", "..")
                    or Path(folder_name).name != folder_name
                ):
                    raise PlaylistIndexError("Invalid folder in playlist index")
            elif any(
                item["folder"].casefold() == folder_name.casefold() for item in self.index.values()
            ):
                # Two distinct playlists can share a title. Don't merge their downloads.
                suffix = playlist_folder_name(self.playlist_id)[:32]
                folder_name = playlist_folder_name(f"[{suffix}] {folder_name}")
        self.folder = self.root / folder_name
        if self.folder.is_symlink():
            raise PlaylistIndexError("Refusing to follow a playlist folder symlink")

    def remember(self, music_id: str | None = None) -> None:
        """Persist the ID mapping atomically, only after a successful save or match."""
        if not self.playlist_id or not self.selected:
            return
        record = {**self.binding, "folder": self.folder.name, "title": self.title}
        if music_id:
            record.update(music_id=music_id, music_title=self.title)
        if record == self.binding:
            return
        self.index[self.playlist_id] = record
        with TemporaryDirectory(dir=self.root, prefix=".playlist-") as staging:
            pending = Path(staging) / self.index_path.name
            pending.write_text(
                json.dumps(self.index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            pending.chmod(0o600)
            pending.replace(self.index_path)
        self.binding = record

    def music_target(self) -> str:
        """Choose an existing Music ID or request a separate playlist for a name collision."""
        if self.binding.get("music_id"):
            return self.binding["music_id"]
        # A different YouTube playlist may already own a same-named Music playlist.
        if any(item.get("music_title") == self.title for item in self.index.values()):
            return "new"
        return ""

    def _scan(self) -> None:
        """Index existing audio files by video ID and bitrate."""
        folder = self.folder
        if not folder.is_dir():
            return
        for path in sorted(folder.glob(f"*.{self.audio_format}")):
            if path.is_symlink() or not path.is_file():
                continue
            video_id = source_id(path)
            if not video_id:
                continue
            match = re.search(r"(\d+kbps)\)?$", path.stem)
            label = match.group(1) if match else ""
            self.existing[video_id, label] = path

    def match_filter(self, info: Mapping[str, Any], *, incomplete: bool = False) -> str | None:
        """yt-dlp calls this on the flat entry before requesting streams or artwork."""
        index = info.get("playlist_index")
        video_id = info.get("id")
        if not index or not video_id:
            return None
        if self.title is None:
            self._bind(info)
            self._scan()
        if self.qualities and all((video_id, q) in self.existing for q in self.qualities):
            self.skipped.add(index)
            for quality in self.qualities:
                self.select(info, self.existing[video_id, quality])
            return "Already downloaded"
        return None

    def select(self, info: Mapping[str, Any], path: Path) -> None:
        """Keep one copy per video for Music, even with multiple output bitrates."""
        self.audio_files.add(path)
        if info.get("playlist_index"):
            self.selected.setdefault(info["id"], (info["playlist_index"], path))

    def paths(self) -> list[Path]:
        """Return one selected file per video in playlist order."""
        return [path for _, path in sorted(self.selected.values())]
