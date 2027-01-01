import argparse
import sys

from yt_music_dl import config
from yt_music_dl.core.downloader import YtMusicDownloader
from yt_music_dl.ui.interactive import run_interactive_session
from yt_music_dl.utils.system import check_dependencies, console
from yt_music_dl.version import __version__


def create_parser() -> argparse.ArgumentParser:
    """Build the CLI parser with the current configuration defaults."""
    parser = argparse.ArgumentParser(
        description="🎵 YouTube Music High-Quality Audio Downloader CLI & Interactive Studio",
        formatter_class=argparse.RawTextHelpFormatter,
    )

    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"dus-yt-music-dl {__version__}",
        help="Show program's version number and exit",
    )

    parser.add_argument(
        "url",
        nargs="?",
        help="YouTube Music track or playlist URL (e.g., https://music.youtube.com/watch?v=...)",
    )

    parser.add_argument(
        "-i",
        "--interactive",
        action="store_true",
        help=(
            "Launch interactive CloudCode-style REPL dashboard (Default when run with no arguments)"
        ),
    )

    _add_audio_options(parser)
    _add_run_options(parser)
    _add_auth_options(parser)
    _add_integration_options(parser)
    return parser


def _add_audio_options(parser: argparse.ArgumentParser) -> None:
    """Register audio encoding and filename options."""
    parser.add_argument(
        "-f",
        "--format",
        choices=config.SUPPORTED_FORMATS,
        default=config.DEFAULT_FORMAT,
        help="Audio format to convert into (default: mp3 [320kbps])",
    )

    parser.add_argument(
        "-q",
        "--quality",
        default="best",
        help="Audio quality preset ('best', 'medium', 'low') or numeric bitrate (default: best)",
    )

    parser.add_argument(
        "-m",
        "--multi-quality",
        action="store_true",
        help="4-in-1 multi-quality download (generates 320k, 256k, 192k, 128k simultaneously)",
    )

    parser.add_argument(
        "--qualities",
        default="320k,256k,192k,128k",
        help=(
            "Custom comma-separated bitrates for multi-quality "
            "download (default: 320k,256k,192k,128k)"
        ),
    )

    parser.add_argument(
        "-n",
        "--naming-style",
        choices=["clean", "formal"],
        default="clean",
        help=(
            "Filename styling: 'clean' (Artist-Title-320kbps.mp3) "
            "or 'formal' (Artist - Title (320kbps).mp3)"
        ),
    )


def _add_run_options(parser: argparse.ArgumentParser) -> None:
    """Register inspection, playlist and simulation options."""
    parser.add_argument(
        "-F",
        "--list-formats",
        action="store_true",
        help="Inspect and display all available audio streams without downloading",
    )

    parser.add_argument(
        "-b",
        "--batch",
        action="store_true",
        help="Force playlist mode for mixed links (playlist URLs are detected automatically)",
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate the download and show what would be downloaded without saving files",
    )


def _add_auth_options(parser: argparse.ArgumentParser) -> None:
    """Register authentication and player options."""
    parser.add_argument(
        "-a",
        "--auth-mode",
        choices=["android", "browser", "cookiefile", "none"],
        default=config.DEFAULT_AUTH_MODE,
        help=(
            "Authentication mode: 'android' (Cookie-free mobile "
            "phone emulation [default]), 'browser', 'cookiefile'"
        ),
    )

    parser.add_argument(
        "-B",
        "--browser",
        default=None,
        help=(
            "Browser name to extract cookies from if using "
            "browser auth (firefox, chrome, edge, brave, opera)"
        ),
    )

    parser.add_argument(
        "-C",
        "--cookies",
        default=None,
        help="Path to custom Netscape/Mozilla formatted cookies.txt file",
    )

    parser.add_argument(
        "--client",
        default=None,
        help=(
            "Override player clients (default: automatic "
            "for playlists, android,ios for single songs)"
        ),
    )

    parser.add_argument(
        "--no-cookies",
        action="store_true",
        help="Enforce cookie-free mode (Default behavior is already cookie-free Android emulation)",
    )


def _add_integration_options(parser: argparse.ArgumentParser) -> None:
    """Register library, lyrics and output options."""
    parser.add_argument(
        "--apple-music",
        action=argparse.BooleanOptionalAction,
        default="apple-music" in config.LOCAL_FEATURES,
        help=(
            "Add playlists to Music (macOS) or iTunes "
            "(Windows). Elsewhere, prepare a folder to import."
        ),
    )

    parser.add_argument(
        "--lyrics",
        action=argparse.BooleanOptionalAction,
        default="lyrics" in config.LOCAL_FEATURES,
        help=(
            "Look up missing plain lyrics by title and artist on LRCLIB, including existing files."
        ),
    )

    parser.add_argument(
        "-o",
        "--output",
        default=None,
        help=f"Directory to save downloaded files (default: {config.OUTPUT_DIR})",
    )


def _create_downloader(args: argparse.Namespace) -> YtMusicDownloader:
    """Resolve authentication overrides before creating the downloader."""
    if args.cookies:
        auth_mode = "cookiefile"
    elif args.browser:
        auth_mode = "browser"
    elif args.no_cookies:
        auth_mode = "android"
    else:
        auth_mode = args.auth_mode

    clients = (
        [client.strip() for client in args.client.split(",") if client.strip()]
        if args.client
        else None
    )

    return YtMusicDownloader(
        output_dir=args.output,
        audio_format=args.format,
        quality=args.quality,
        auth_mode=auth_mode,
        browser=args.browser,
        cookiefile=args.cookies,
        player_clients=clients,
        dry_run=args.dry_run,
        batch=args.batch,
        apple_music=args.apple_music,
        lyrics=args.lyrics,
    )


def main() -> None:
    """Run the interactive session or dispatch a single command."""
    try:
        # If no CLI arguments passed, start interactive REPL dashboard
        if len(sys.argv) == 1:
            run_interactive_session()
            return

        parser = create_parser()
        args = parser.parse_args()

        if args.output:
            config.set_output_dir(args.output)

        if args.interactive or not args.url:
            run_interactive_session(
                output_dir=args.output,
                apple_music=args.apple_music,
                lyrics=args.lyrics,
                batch=args.batch,
            )
            return

        # Verify runtime dependencies (yt-dlp, ffmpeg, node)
        if not check_dependencies():
            sys.exit(1)

        url = args.url.strip()

        downloader = _create_downloader(args)
        if args.list_formats:
            success = downloader.list_formats(url)
            sys.exit(0 if success else 1)

        qualities = None
        if args.multi_quality:
            qualities = [
                quality.strip() for quality in args.qualities.split(",") if quality.strip()
            ]
        success = downloader.download(url, naming_style=args.naming_style, qualities=qualities)
        sys.exit(0 if success else 1)
    except (KeyboardInterrupt, EOFError):
        console.print("\n\n[bold yellow]Operation cancelled by user. Goodbye![/bold yellow] 👋\n")
        sys.exit(0)


if __name__ == "__main__":
    main()
