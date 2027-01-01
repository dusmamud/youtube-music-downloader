import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlsplit

import yt_dlp
from rich.markup import escape
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)
from yt_dlp.postprocessor import PostProcessor

from yt_music_dl import config
from yt_music_dl.core.apple_files import export_playlist
from yt_music_dl.core.apple_music import update_music_playlist
from yt_music_dl.core.catalog import SongCatalog
from yt_music_dl.core.device_profiler import get_device_headers, get_random_android_device
from yt_music_dl.core.itunes import update_itunes_playlist
from yt_music_dl.core.lyrics import fill_missing_lyrics
from yt_music_dl.core.metadata import (
    apply_perfect_metadata,
    get_square_cover_bytes,
    repair_metadata,
    track_identity,
)
from yt_music_dl.core.playlist import PlaylistFiles, PlaylistIndexError, quality_label
from yt_music_dl.utils.formatters import format_filename, playlist_folder_name, sanitize_name
from yt_music_dl.utils.system import (
    console,
    handle_cookie_error_suggestion,
    log_error,
    log_info,
    log_success,
    log_warning,
)


def trigger_android_media_scan(file_path: Path) -> None:
    """Notifies Android system media scanner so the track immediately appears in music players."""
    import shutil

    if shutil.which("termux-media-scan"):
        try:
            subprocess.run(["termux-media-scan", str(file_path)], capture_output=True, timeout=5)
        except Exception:
            pass


def music_app() -> str:
    """Name the Apple library this computer can automate, if any."""
    return {"darwin": "Music", "win32": "iTunes"}.get(sys.platform, "")


def iphone_help(app: str) -> str:
    """Explain the last step. Apple offers no API for syncing a device."""
    if app == "Music":
        cable = "connect it to this Mac, open Finder, select the iPhone, then Music > Sync"
    else:
        cable = (
            "connect it to this PC, open the iPhone in iTunes (or Apple Devices), then Music > Sync"
        )
    return (
        f"To get these songs on your iPhone, {cable}. With Apple Music or iTunes Match, "
        "turn on Sync Library on both devices instead."
    )


def is_playlist_url(url: str) -> bool:
    """Detect playlist pages while keeping shared song links single by default."""
    parsed = urlsplit(url)
    if parsed.path.startswith(("/browse/VL", "/browse/MP", "/channel/VL", "/channel/MP")):
        return True
    query = parse_qs(parsed.query)
    return parsed.path.rstrip("/") == "/playlist" or (
        parsed.path.rstrip("/") == "/watch" and "list" in query and "v" not in query
    )


class TrackOutputPP(PostProcessor):
    """Finalize each converted file while yt-dlp still has its own entry metadata."""

    def __init__(
        self,
        output_dir: Path,
        audio_format: str,
        naming_style: str,
        quality: str,
        qualities: Optional[List[str]] = None,
    ) -> None:
        """Track output files and conversion results for one attempt."""
        super().__init__()
        self.output_dir = output_dir
        self.audio_format = audio_format
        self.naming_style = naming_style
        self.transcode = qualities is not None
        self.qualities = qualities if qualities is not None else [quality]
        self.files = PlaylistFiles(output_dir, audio_format, self.qualities)
        self.catalog = SongCatalog()
        self.reused = 0
        self.results = []
        self.failed = False

    def _destination(self, info: Dict[str, Any], quality: str) -> Path:
        """Choose a destination without overwriting another playlist entry."""
        artist, title = track_identity(info)
        folder = self.output_dir
        prefix = ""
        index = info.get("playlist_index")
        if index:
            playlist = (
                info.get("playlist_title")
                or info.get("playlist")
                or info.get("playlist_id")
                or "Playlist"
            )
            folder = self.files.folder or folder / playlist_folder_name(playlist)
            if folder.is_symlink():
                raise OSError(f"Playlist folder is a symbolic link: {folder}")
            width = max(2, len(str(info.get("playlist_count") or info.get("n_entries") or 0)))
            prefix = f"{index:0{width}d} - "
        folder.mkdir(parents=True, exist_ok=True)
        filename = format_filename(
            artist, title, quality, self.audio_format, self.naming_style, prefix
        )
        dest = folder / filename
        if index and dest.exists():
            # Another video may have occupied this position before a reorder.
            prefix += sanitize_name(info["id"])[:24] + " - "
            dest = folder / format_filename(
                artist, title, quality, self.audio_format, self.naming_style, prefix
            )
            if dest.exists():
                raise OSError(f"Output already exists: {dest.name}")
        return dest

    def _transcode(self, source: Path, target: Path, bitrate: str) -> None:
        """Encode one output at the selected bitrate using FFmpeg."""
        codecs = {"mp3": "libmp3lame", "m4a": "aac", "opus": "libopus", "flac": "flac"}
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(source),
            "-vn",
            "-acodec",
            codecs[self.audio_format],
        ]
        if self.audio_format != "flac":
            cmd.extend(["-b:a", f"{bitrate}k"])
        subprocess.run([*cmd, str(target)], check=True, capture_output=True, text=True)

    def run(self, info: Dict[str, Any]) -> tuple[list[str], Dict[str, Any]]:
        """Resolve shared track details and finalize each requested bitrate."""
        source = Path(info["filepath"])
        info = self.catalog.resolve(info)
        cover = get_square_cover_bytes(info, catalog=self.catalog)
        if not cover:
            log_warning(
                f"No usable cover for {escape(info['title'])}. Saving audio with text tags only."
            )

        for quality in self.qualities:
            try:
                self._save_quality(source, info, quality, cover)
            except (OSError, ValueError, subprocess.CalledProcessError) as exc:
                self.failed = True
                log_error(
                    f"Could not save {escape(info['title'])}: {getattr(exc, 'stderr', None) or exc}"
                )

        # Only multi-quality mode leaves the downloaded source in the staging directory.
        return ([str(source)] if self.transcode else []), info

    def _save_quality(
        self, source: Path, info: dict[str, Any], quality: str, cover: bytes | None
    ) -> None:
        """Reuse an existing output or tag and move one converted file into place."""
        existing = self.files.existing.get((info.get("id"), quality_label(quality)))
        if existing:
            self.files.select(info, existing)
            self.reused += 1
            return
        audio = source
        if self.transcode:
            bitrate = quality.lower().removesuffix("k")
            if not bitrate.isdecimal():
                raise ValueError(f"Invalid bitrate: {quality}")
            audio = source.with_name(f"{source.stem}-encoded.{self.audio_format}")
            self._transcode(source, audio, bitrate)
            quality = f"{bitrate}kbps"

        dest = self._destination(info, quality)
        if not audio.is_file() or audio.suffix.lower() != f".{self.audio_format}":
            raise OSError(f"Expected converted {self.audio_format} file is missing")
        tagged = apply_perfect_metadata(audio, info, cover)
        if not tagged:
            self.failed = True
        audio.replace(dest)
        self.files.select(info, dest)
        info["filepath"] = str(dest)
        size_mb = dest.stat().st_size / (1024 * 1024)
        self.results.append(
            {
                "filename": dest.name,
                "path": dest,
                "size_mb": size_mb,
                "quality": quality,
                "cover_embedded": bool(cover and tagged),
            }
        )
        log_success(f"Saved [bold white]{escape(str(dest))}[/bold white] ({size_mb:.2f} MB)")
        trigger_android_media_scan(dest)


class YtMusicDownloader:
    """Coordinate extraction, local file processing and optional library updates."""

    def __init__(
        self,
        output_dir: Optional[str] = None,
        audio_format: str = config.DEFAULT_FORMAT,
        quality: str = config.DEFAULT_QUALITY,
        auth_mode: str = config.DEFAULT_AUTH_MODE,
        browser: Optional[str] = None,
        cookiefile: Optional[str] = None,
        player_clients: Optional[List[str]] = None,
        use_cookies: Optional[bool] = None,
        dry_run: bool = False,
        batch: bool = False,
        max_retries: int = config.MAX_RETRIES,
        retry_delay: int = config.RETRY_DELAY,
        apple_music: bool = False,
        lyrics: bool = False,
    ) -> None:
        """Resolve output, retry and authentication settings for this session."""
        self.output_dir = Path(output_dir or config.OUTPUT_DIR).expanduser()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.audio_format = audio_format.lower()
        self.quality = quality.lower()
        self.dry_run = dry_run
        self.batch = batch
        self.apple_music = apple_music
        self.lyrics = lyrics
        self.max_retries = max_retries
        self.retry_delay = retry_delay

        self._set_auth_mode(auth_mode, browser, cookiefile, use_cookies)
        self.player_clients = player_clients
        self.standard_clients = False

        # Generate a fresh randomized modern Android smartphone profile for this session
        self.device_profile = get_random_android_device()

        # Progress tracking
        self.progress: Optional[Progress] = None
        self.task_id = None

    def _set_auth_mode(
        self,
        auth_mode: str,
        browser: str | None,
        cookiefile: str | None,
        use_cookies: bool | None,
    ) -> None:
        """Apply credential precedence, including the legacy use_cookies option."""
        self.cookiefile = Path(cookiefile) if cookiefile else None
        self.browser = browser

        if cookiefile:
            self.auth_mode = "cookiefile"
        elif browser:
            self.auth_mode = "browser"
        elif use_cookies is True:
            self.auth_mode = "browser"
            self.browser = self.browser or config.DEFAULT_BROWSER
        elif use_cookies is False or auth_mode in ("android", "none"):
            self.auth_mode = "android"
        else:
            self.auth_mode = auth_mode

    def _progress_hook(self, progress_data: Dict[str, Any]) -> None:
        """Hook called by yt-dlp during download progress."""
        if self.dry_run:
            return

        status = progress_data.get("status")
        if status == "downloading":
            total_bytes = (
                progress_data.get("total_bytes") or progress_data.get("total_bytes_estimate") or 0
            )
            downloaded = progress_data.get("downloaded_bytes") or 0

            if self.progress is None:
                self.progress = Progress(
                    SpinnerColumn(),
                    TextColumn("[bold cyan]{task.description}"),
                    BarColumn(bar_width=40),
                    "[progress.percentage]{task.percentage:>3.0f}%",
                    DownloadColumn(),
                    TransferSpeedColumn(),
                    TimeRemainingColumn(),
                    console=console,
                )
                self.progress.start()
                self.task_id = self.progress.add_task("Downloading audio...", total=total_bytes)

            if self.task_id is not None:
                if total_bytes and self.progress.tasks[self.task_id].total != total_bytes:
                    self.progress.update(self.task_id, total=total_bytes)
                self.progress.update(self.task_id, completed=downloaded)

        elif status == "finished":
            if self.progress and self.task_id is not None:
                self.progress.update(
                    self.task_id,
                    description="[bold green]Download complete! Converting & Tagging...",
                )
                self.progress.stop()
                self.progress = None
                self.task_id = None

    def _preferred_quality(self) -> str:
        """Map a preset or numeric rate to a format-specific FFmpeg value."""
        bitrate = self.quality.removesuffix("k")
        if self.audio_format == "mp3":
            if bitrate in ("320", "256", "192", "128"):
                return bitrate
            return {"medium": "192", "5": "192", "low": "128", "9": "128"}.get(bitrate, "320")
        if self.audio_format == "m4a":
            return bitrate if bitrate in ("256", "192", "128", "48") else "256"
        if self.audio_format == "opus":
            return bitrate if bitrate in ("160", "141", "128", "96") else "160"
        return "0"  # FLAC has no target bitrate.

    def _build_ydl_opts(
        self, simulate_override: Optional[bool] = None, *, url: str = ""
    ) -> Dict[str, Any]:
        """
        Builds dictionary of options passed to yt_dlp.YoutubeDL.
        Optimizes audio stream selection, mobile InnerTube client spoofing, and bitrates.
        """
        is_simulated = self.dry_run if simulate_override is None else simulate_override
        playlist = self.batch or is_playlist_url(url)

        format_spec = "ba[vcodec=none]/bestaudio/best"
        if self.audio_format == "opus":
            format_spec = "251/ba[ext=webm]/ba[vcodec=none]/bestaudio/best"

        postprocessors = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": self.audio_format,
                "preferredquality": self._preferred_quality(),
            },
        ]

        ydl_opts: Dict[str, Any] = {
            "format": format_spec,
            "outtmpl": "%(autonumber)s.%(ext)s",
            "writethumbnail": False,
            "allow_playlist_files": False,
            "postprocessors": [] if is_simulated else postprocessors,
            "noplaylist": not playlist,
            "nopart": True,  # Disables .part files to avoid Windows file locks [WinError 32]
            "continuedl": False,  # Disables partial resume to prevent HTTP 416 range errors
            "windowsfilenames": True,  # Strips/replaces illegal Windows filesystem characters
            "quiet": True,
            "no_warnings": True,  # Suppress benign SABR/PO Token warnings.
            "progress_hooks": [self._progress_hook],
            "retries": 3,
            "fragment_retries": 3,
            "socket_timeout": config.SOCKET_TIMEOUT,
            "simulate": is_simulated,
            # Node.js challenge solving runtime
            "js_runtimes": {"node": {}},
            "remote_components": {"ejs:github"},
        }

        self._configure_auth(ydl_opts, playlist)
        return ydl_opts

    def _configure_auth(self, ydl_opts: dict[str, Any], playlist: bool) -> None:
        """Apply client and credential settings to the extraction options."""
        if self.auth_mode == "android" and not self.standard_clients:
            # Leave playlist pages and their players on yt-dlp's defaults. Forcing
            # mobile clients can yield only storyboard images for every entry.
            if self.player_clients or not playlist:
                ydl_opts["extractor_args"] = {
                    "youtube": {
                        "player_client": self.player_clients or config.DEFAULT_PLAYER_CLIENTS
                    }
                }
            if not playlist:
                ydl_opts["http_headers"] = get_device_headers(self.device_profile)
        elif self.auth_mode == "android" and not playlist:
            ydl_opts["extractor_args"] = {
                "youtube": {"player_client": config.FALLBACK_PLAYER_CLIENTS}
            }
        elif self.auth_mode == "browser":
            browser_name = self.browser or config.DEFAULT_BROWSER
            ydl_opts["cookiesfrombrowser"] = (browser_name,)
        elif self.auth_mode == "cookiefile" and self.cookiefile:
            ydl_opts["cookiefile"] = str(self.cookiefile)

    def _use_standard_clients(self, exc: Exception, playlist: bool) -> bool:
        """Switch once when YouTube offers the default phone clients no audio."""
        if (
            self.auth_mode != "android"
            or playlist
            or self.player_clients
            or self.standard_clients
            or "requested format is not available" not in str(exc).lower()
        ):
            return False
        self.standard_clients = True
        log_info("YouTube offered no audio to the phone client. Trying the standard clients...")
        return True

    def list_formats(self, url: str) -> bool:
        """Inspects and lists all available audio streams for the given URL."""
        from yt_music_dl.ui.banner import display_formats_table

        log_info(f"Extracting format details for: [white]{url}[/white]")
        ydl_opts = self._build_ydl_opts(simulate_override=True, url=url)
        ydl_opts["extract_flat"] = False

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
                if not info:
                    log_error("Could not fetch information for URL.")
                    return False

                title = info.get("title", "Unknown Title")
                formats = info.get("formats", [])
                display_formats_table(formats, title=f"Formats for: {title}")
                return True
        except Exception as e:
            if self._use_standard_clients(e, self.batch or is_playlist_url(url)):
                return self.list_formats(url)
            self._handle_extraction_exception(e)
            return False

    def download(
        self, url: str, naming_style: str = "clean", *, qualities: Optional[List[str]] = None
    ) -> bool:
        """Download a song or playlist and report whether all entries were processed."""
        success, _ = self._download(url, naming_style, qualities)
        return success

    def download_multi_quality(
        self,
        url: str,
        qualities: Optional[List[str]] = None,
        naming_style: str = "clean",
    ) -> List[Dict[str, Any]]:
        """Download each track once and create the requested bitrates locally."""
        if qualities is None:
            qualities = ["320k", "256k", "192k", "128k"]
        _, results = self._download(url, naming_style, qualities)
        return results

    def _download(
        self, url: str, naming_style: str, qualities: Optional[List[str]]
    ) -> tuple[bool, List[Dict[str, Any]]]:
        """Retry failed attempts while retaining completed files and partial results."""
        playlist = self.batch or is_playlist_url(url)
        bitrate = self._preferred_quality()
        quality = f"{bitrate}kbps" if bitrate != "0" else ""
        self._log_request(url, playlist, quality, qualities)
        attempt = 0
        current_delay = self.retry_delay

        while attempt < self.max_retries:
            attempt += 1
            try:
                processor = TrackOutputPP(
                    self.output_dir, self.audio_format, naming_style, quality, qualities
                )
                info = self._extract(url, playlist, processor)
                return self._finish_download(url, playlist, processor, info)
            except PlaylistIndexError as exc:
                log_error(escape(str(exc)))
                return False, []
            except Exception as e:
                self._stop_progress()
                if self._use_standard_clients(e, playlist):
                    attempt -= 1
                    continue

                is_retryable, delay_to_use = self._analyze_error(e, attempt, current_delay)
                if not is_retryable or attempt >= self.max_retries:
                    log_error(f"Download failed after {attempt} attempt(s): {e}")
                    return False, []

                log_warning(f"Attempt {attempt} failed. Retrying in {delay_to_use:.1f}s...")
                time.sleep(delay_to_use)
                current_delay *= config.BACKOFF_FACTOR

        return False, []

    def _stop_progress(self) -> None:
        """Close the display after an interrupted attempt."""
        if self.progress:
            try:
                self.progress.stop()
            except Exception:
                pass
            self.progress = None

    def _log_request(
        self, url: str, playlist: bool, quality: str, qualities: list[str] | None
    ) -> None:
        """Describe the destination and selected mode once per request."""
        action = "Updating playlist" if playlist else "Downloading"
        if self.dry_run:
            action = "Simulating"
        log_info(f"{action} [white]{escape(url)}[/white]")
        label = ", ".join(qualities) if qualities else quality or "lossless"
        log_info(
            f"Target format: [green]{self.audio_format.upper()}[/green] "
            f"| Quality: [green]{label}[/green]"
        )
        log_info(f"Output folder: [dim]{escape(str(self.output_dir))}[/dim]")

        if self.auth_mode == "android" and playlist:
            log_info("Mode: [bold green]Playlist (cookie-free)[/bold green]")
        elif self.auth_mode == "android":
            log_info(
                "Mode: [bold green]Android Phone Emulation[/bold green] (Device: "
                f"[cyan]{self.device_profile['brand']} "
                f"{self.device_profile['model']}[/cyan] • [yellow]Cookie-Free[/yellow])"
            )
        elif self.auth_mode == "browser":
            log_info(
                "Mode: [bold cyan]Browser Cookies Auth[/bold cyan] (Browser: "
                f"[white]{self.browser or config.DEFAULT_BROWSER}[/white])"
            )
        elif self.auth_mode == "cookiefile":
            log_info(
                "Mode: [bold cyan]Cookiefile Auth[/bold cyan] "
                f"(File: [white]{self.cookiefile}[/white])"
            )

    def _extract(self, url: str, playlist: bool, processor: TrackOutputPP) -> dict[str, Any] | None:
        """Stage a single extraction attempt in a private temporary folder."""
        opts = self._build_ydl_opts(url=url)
        opts["ignoreerrors"] = playlist
        if processor.transcode:
            opts["format"] = "251/ba[vcodec=none]/bestaudio/best"
            opts["postprocessors"] = []

        # Stage only this run's files. No guessing filenames or scanning other downloads.
        with TemporaryDirectory(dir=self.output_dir, prefix=".yt-music-") as staging:
            opts["paths"] = {"home": staging}
            if playlist and not self.dry_run:
                opts["match_filter"] = processor.files.match_filter
            with yt_dlp.YoutubeDL(opts) as ydl:
                if not self.dry_run:
                    ydl.add_post_processor(processor, when="after_move")
                return ydl.extract_info(url, download=not self.dry_run)

    def _finish_download(
        self, url: str, playlist: bool, processor: TrackOutputPP, info: dict[str, Any] | None
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Validate the extraction and report any incomplete playlist entries."""
        if not info:
            log_error("No track info received.")
            return False, []
        entries = info.get("entries", [info])
        if self.dry_run:
            if not entries or not all(entries):
                log_warning("Some tracks could not be inspected.")
                return False, []
            log_success(f"[DRY-RUN] Successfully simulated: {escape(info.get('title') or url)}")
            return True, []

        files = processor.files
        if files.skipped:
            log_info(
                f"Skipped {len(files.skipped)} existing track(s). "
                f"Saved {len(processor.results)} new file(s)."
            )
        if not processor.results and not files.skipped:
            log_error("No audio files were saved.")
            return False, []
        self._update_metadata(processor)
        if self.apple_music and playlist and files.selected:
            title = info.get("title") or files.title or "Playlist"
            if not self._update_library(title, files):
                return False, processor.results
        # yt-dlp removes filtered entries from its returned entries list.
        expected = len(entries) * len(processor.qualities)
        if (
            processor.failed
            or not all(entries)
            or len(processor.results) + processor.reused < expected
        ):
            log_warning("Some tracks could not be processed. Finished files have been kept.")
            return False, processor.results
        return True, processor.results

    def _update_metadata(self, processor: TrackOutputPP) -> None:
        """Persist the playlist index and refresh metadata on local files."""
        files = processor.files
        try:
            files.remember()
        except OSError as exc:
            log_warning(f"Couldn't save the playlist index: {escape(str(exc))}")
        if files.skipped or processor.reused:
            repair_metadata(
                sorted(files.audio_files.intersection(files.existing.values())),
                files.title or "",
                processor.catalog,
            )
        if self.lyrics:
            try:
                fill_missing_lyrics(sorted(files.audio_files))
            except Exception as exc:
                # A metadata failure must never trigger another media download.
                log_warning(f"Could not finish the lyrics update: {escape(str(exc))}")

    def _update_library(self, title: str, files: PlaylistFiles) -> bool:
        """Update Music or iTunes. Without one, leave a folder ready for manual import."""
        app = music_app()
        if app:
            update = update_itunes_playlist if app == "iTunes" else update_music_playlist
            try:
                added, total, music_id = update(
                    title,
                    files.paths(),
                    files.music_target(),
                    files.binding.get("music_title", ""),
                    lyrics=self.lyrics,
                )
                files.remember(music_id)
                log_success(f"{app} → {escape(title)} · {added} added, {total} total")
                log_info(iphone_help(app))
                return True
            except Exception as exc:
                detail = getattr(exc, "stderr", None) or exc
                log_warning(
                    f"{app} update failed. Files are safe. Retry "
                    f"the same playlist. {escape(str(detail))}"
                )
        try:
            playlist = export_playlist(title, files.paths())
        except Exception as exc:
            detail = getattr(exc, "stderr", None) or exc
            log_warning(f"Could not prepare files for Apple Music: {escape(str(detail))}")
            return False
        log_success(f"Ready for Apple Music or iTunes → {escape(str(playlist))}")
        log_info(
            "On a Mac or Windows PC, copy this folder over if needed, then choose "
            "File > Library > Import Playlist and select "
            "the .m3u8 file. Then sync your iPhone there."
        )
        # An automation failure still counts, so scripts can tell and retry.
        return not app

    def _analyze_error(
        self, e: Exception, attempt: int, current_delay: float
    ) -> tuple[bool, float]:
        """Determine whether to retry and how long to wait after a failure."""
        msg = str(e).lower()
        if "429" in msg or "too many requests" in msg:
            backoff_delay = max(current_delay, 10.0) * (1.5**attempt)
            log_warning(
                "HTTP 429 Rate Limit detected! Applying "
                f"exponential backoff ({backoff_delay:.1f}s)..."
            )
            return True, backoff_delay

        if (
            "416" in msg
            or "requested range not satisfiable" in msg
            or "winerror 32" in msg
            or "being used by another process" in msg
        ):
            log_warning(
                "Windows file lock or partial range mismatch detected. Purging partial downloads..."
            )
            return True, current_delay + 2.0

        if "confirm you're not a bot" in msg or "sign in" in msg or "age" in msg:
            log_warning("YouTube authentication challenge or age-restriction encountered.")
            if self.auth_mode == "android":
                log_info(
                    "[dim]Tip: For age-restricted/private tracks, use [bold cyan]--browser "
                    "firefox[/bold cyan] or [bold cyan]--cookies cookies.txt[/bold cyan].[/dim]"
                )
            return True, current_delay

        if "cookie" in msg or "sqlite" in msg or "database is locked" in msg:
            handle_cookie_error_suggestion(
                browser_name=self.browser or "firefox",
                cookie_file=str(self.cookiefile) if self.cookiefile else None,
            )
            return False, current_delay

        if "timeout" in msg or "connection reset" in msg or "temporary failure" in msg:
            log_warning("Network glitch/timeout detected.")
            return True, current_delay

        return True, current_delay

    def _handle_extraction_exception(self, e: Exception) -> None:
        """Explain a format inspection failure and offer cookie help when relevant."""
        msg = str(e).lower()
        if "cookie" in msg or "sqlite" in msg or "database is locked" in msg:
            handle_cookie_error_suggestion(
                browser_name=self.browser or "firefox",
                cookie_file=str(self.cookiefile) if self.cookiefile else None,
            )
        else:
            log_error(f"Failed to inspect formats: {e}")
