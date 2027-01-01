"""
YouTube Music Studio Pro
Audio downloader with Android phone emulation, square artwork and multiple bitrates.
"""

from yt_music_dl.cli import main
from yt_music_dl.core.downloader import YtMusicDownloader
from yt_music_dl.ui.interactive import run_interactive_session
from yt_music_dl.version import __version__

__all__ = [
    "YtMusicDownloader",
    "run_interactive_session",
    "main",
    "__version__",
]
