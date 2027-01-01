"""
Backward compatibility bridge for interactive imports.
Redirects to yt_music_dl.ui.interactive and yt_music_dl.ui.banner.
"""

from yt_music_dl.ui.banner import display_preview_card, print_banner
from yt_music_dl.ui.interactive import fetch_track_preview, run_interactive_session

__all__ = [
    "run_interactive_session",
    "fetch_track_preview",
    "print_banner",
    "display_preview_card",
]

if __name__ == "__main__":
    run_interactive_session()
