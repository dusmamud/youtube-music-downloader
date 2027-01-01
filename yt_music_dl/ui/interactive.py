import re
import sys
from typing import Any, Dict

import yt_dlp
from rich.prompt import Confirm, Prompt
from rich.table import Table

from yt_music_dl import config
from yt_music_dl.core.device_profiler import get_device_headers
from yt_music_dl.core.downloader import YtMusicDownloader, is_playlist_url
from yt_music_dl.ui.banner import display_preview_card, print_banner
from yt_music_dl.utils.system import (
    check_dependencies,
    console,
    log_warning,
)


def fetch_track_preview(
    url: str,
    auth_mode: str = "android",
    browser: str | None = None,
    cookiefile: str | None = None,
    batch: bool = False,
) -> Dict[str, Any]:
    """Fetches track metadata to display an interactive preview card."""
    playlist = batch or is_playlist_url(url)
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "noplaylist": not playlist,
        "js_runtimes": {"node": {}},
        "remote_components": {"ejs:github"},
    }
    # A flat playlist preview only needs the standard desktop tab page.
    if auth_mode == "android" and not playlist:
        ydl_opts["extractor_args"] = {"youtube": {"player_client": ["android", "ios"]}}
        ydl_opts["http_headers"] = get_device_headers()
    elif auth_mode == "browser" and browser:
        ydl_opts["cookiesfrombrowser"] = (browser,)
    elif auth_mode == "cookiefile" and cookiefile:
        ydl_opts["cookiefile"] = str(cookiefile)

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            return info or {}
    except Exception:
        if "extractor_args" not in ydl_opts:
            return {}
    # The phone clients sometimes get no audio. The standard ones usually do.
    ydl_opts["extractor_args"] = {"youtube": {"player_client": config.FALLBACK_PLAYER_CLIENTS}}
    del ydl_opts["http_headers"]
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(url, download=False) or {}
    except Exception:
        return {}


def _choose_format() -> str:
    """Ask which audio format to use for this request."""
    console.print("\n[bold yellow]Step 1: Choose Audio Format[/bold yellow]")
    console.print(
        "  [bold cyan][1][/bold cyan] MP3   - Universal Compatibility "
        "(320k, 256k, 192k, 128k) [bold green][Default][/bold green]"
    )
    console.print(
        "  [bold cyan][2][/bold cyan] M4A   - Pristine Apple AAC (Native 129k Stream Copy / 256k)"
    )
    console.print("  [bold cyan][3][/bold cyan] FLAC  - Lossless PCM Uncompressed (Studio Quality)")
    console.print("  [bold cyan][4][/bold cyan] OPUS  - Next-Gen High-Efficiency Audio")

    choice = Prompt.ask("Select Format", choices=["1", "2", "3", "4"], default="1")
    formats = {"1": "mp3", "2": "m4a", "3": "flac", "4": "opus"}
    return formats[choice]


_BITRATES = {
    "mp3": ("320k", "256k", "192k", "128k"),
    "m4a": ("256k", "192k", "128k", "48k"),
    "opus": ("141k", "160k", "128k", "96k"),
}


def _parse_quality(audio_format: str, choice: str) -> tuple[str, list[str]]:
    """Return the single quality and any requested multi-quality outputs."""
    bitrates = _BITRATES[audio_format]
    options = {str(index): rate for index, rate in enumerate(bitrates, 1)}
    default = "best" if audio_format == "opus" else bitrates[0].removesuffix("k")
    if choice in ("5", "all", "1,2,3,4", "1 2 3 4") or (
        audio_format != "opus" and choice in ("all 4", "4-in-1")
    ):
        # Opus lists the native stream first but exports all rates in descending order.
        if audio_format == "opus":
            return "best", ["160k", "141k", "128k", "96k"]
        return "best", list(bitrates)

    if "," not in choice and " " not in choice:
        return options.get(choice, default).removesuffix("k"), []

    selected = []
    for token in re.split(r"[\s,]+", choice):
        if token in options:
            selected.append(options[token])
        elif audio_format == "mp3" and token.replace("k", "").isdigit():
            selected.append(token.replace("k", "") + "k")
    if len(selected) > 1:
        return "best", list(dict.fromkeys(selected))
    return selected[0].removesuffix("k") if selected else default, []


_QUALITY_MENUS = {
    "mp3": (
        "  [bold cyan][1][/bold cyan] 320 kbps (Best Quality) [bold green][Default][/bold green]",
        "  [bold cyan][2][/bold cyan] 256 kbps (High Quality)",
        "  [bold cyan][3][/bold cyan] 192 kbps (Medium Quality - Matches YouTube Source)",
        "  [bold cyan][4][/bold cyan] 128 kbps (Low Quality - Compact)",
        "  [bold cyan][5][/bold cyan] [bold green]ALL 4 QUALITIES (320k "
        "+ 256k + 192k + 128k ek saath download karo!)[/bold green]",
        "  [dim]💡 Tip: '1' for 320k, '5' ya '1,2,3,4' type karke 4 files ek saath paayein![/dim]",
    ),
    "m4a": (
        "  [bold cyan][1][/bold cyan] 256 kbps AAC (High Quality - "
        "Apple Master Standard) [bold green][Default][/bold green]",
        "  [bold cyan][2][/bold cyan] 192 kbps AAC (Medium Quality)",
        "  [bold cyan][3][/bold cyan] 128 kbps AAC (Low Quality - Compact)",
        "  [bold cyan][4][/bold cyan] 48 kbps AAC (Ultra Compact - ~1 MB Tiny Size)",
        "  [bold cyan][5][/bold cyan] [bold green]ALL 4 QUALITIES "
        "(256k + 192k + 128k + 48k simultaneously!)[/bold green]",
        "  [dim]💡 Tip: '1' for 256k, '5' ya '1,2,3,4' type karke 4 files ek saath paayein![/dim]",
    ),
    "opus": (
        "  [bold cyan][1][/bold cyan] Native Opus (~141 kbps) [bold green][Default][/bold green]",
        "  [bold cyan][2][/bold cyan] 160 kbps Opus",
        "  [bold cyan][3][/bold cyan] 128 kbps Opus",
        "  [bold cyan][4][/bold cyan] 96 kbps Opus",
        "  [bold cyan][5][/bold cyan] [bold green]ALL QUALITIES simultaneously![/bold green]",
    ),
    "flac": (
        "  [bold cyan][1][/bold cyan] Studio Lossless PCM "
        "(Native Best) [bold green][Default][/bold green]",
    ),
}


def _choose_quality(chosen_format: str) -> tuple[str, list[str]]:
    """Display the available rates and parse the user's selection."""
    console.print("\n[bold yellow]Step 2: Choose Audio Quality / Bitrate[/bold yellow]")
    for line in _QUALITY_MENUS[chosen_format]:
        console.print(line)
    if chosen_format == "flac":
        return "best", []
    raw_choice = (
        Prompt.ask("Choose Bitrate [1/2/3/4/5 or e.g. 1,2,3,4]", default="1").strip().lower()
    )
    return _parse_quality(chosen_format, raw_choice)


def _choose_naming_style() -> str:
    """Select the filename layout."""
    console.print("\n[bold yellow]Step 3: Choose Filename Style[/bold yellow]")
    console.print(
        "  [bold cyan][1][/bold cyan] Clean / Safe: "
        "[bold white]Artist-Title-320kbps.mp3[/bold white] (No spaces, "
        "clean hyphens/underscores) [bold green][Default][/bold green]"
    )
    console.print(
        "  [bold cyan][2][/bold cyan] Formal:       "
        "[bold white]Artist - Title (320kbps).mp3[/bold white]"
    )

    name_choice = Prompt.ask("Select Filename Style", choices=["1", "2"], default="1")
    return "clean" if name_choice == "1" else "formal"


def _choose_auth(playlist: bool) -> tuple[str, str | None, str | None]:
    """Return the selected mode, browser and cookie file."""
    console.print("\n[bold yellow]Step 4: Device Identity & Authentication[/bold yellow]")
    if playlist:
        console.print(
            "  [bold cyan][1][/bold cyan] Automatic player selection "
            "(cookie-free) [bold green][Default][/bold green]"
        )
    else:
        console.print(
            "  [bold cyan][1][/bold cyan] [bold green]Android Phone Emulation[/bold green] "
            "(Zero cookies needed, random mobile device "
            "identity) [bold green][Default][/bold green]"
        )
    console.print("  [bold cyan][2][/bold cyan] Firefox Browser Cookies (Windows Safe)")
    console.print("  [bold cyan][3][/bold cyan] Chrome Browser Cookies")
    console.print("  [bold cyan][4][/bold cyan] Microsoft Edge Browser Cookies")
    console.print("  [bold cyan][5][/bold cyan] Custom cookies.txt File Path")

    auth_choice = Prompt.ask("Select Mode", choices=["1", "2", "3", "4", "5"], default="1")
    browsers = {"2": "firefox", "3": "chrome", "4": "edge"}
    if auth_choice in browsers:
        return "browser", browsers[auth_choice], None
    if auth_choice == "5":
        chosen_cookiefile = Prompt.ask("Enter full path to cookies.txt").strip(" \"'")
        return "cookiefile", None, chosen_cookiefile
    return "android", None, None


def _show_summary(results: list[dict[str, Any]]) -> None:
    """Show the files produced for each bitrate."""
    summary_table = Table(title="✨ Multi-Quality Download Summary", border_style="green")
    summary_table.add_column("Filename", style="bold white")
    summary_table.add_column("Bitrate", style="cyan", justify="center")
    summary_table.add_column("Filesize", style="green", justify="right")
    summary_table.add_column("Cover Art", style="magenta", justify="center")

    for result in results:
        summary_table.add_row(
            result["filename"],
            result["quality"],
            f"{result['size_mb']:.2f} MB",
            "Embedded" if result["cover_embedded"] else "Unavailable",
        )
    console.print(summary_table)


def _show_preview(url: str, batch: bool, lyrics: bool, apple_music: bool) -> None:
    """Show the preview and any enabled integration notices."""
    with console.status("[bold yellow]Inspecting YouTube Music stream..."):
        info = fetch_track_preview(url, batch=batch)

    if info:
        display_preview_card(info)
    else:
        log_warning("Could not fetch pre-download preview, but proceeding directly to download...")

    if lyrics:
        console.print(
            "[cyan]Missing lyrics will be looked up by song title and artist on LRCLIB.[/cyan]"
        )
    if apple_music and (batch or is_playlist_url(url)):
        console.print(
            "[cyan]This playlist will also be added to Apple "
            "Music or iTunes, or prepared for import.[/cyan]"
        )


def _download_selection(
    url: str, output_dir: str, separator_width: int, *, batch: bool, apple_music: bool, lyrics: bool
) -> None:
    """Collect the requested format and credentials, then run one download."""
    chosen_format = _choose_format()
    quality, qualities = _choose_quality(chosen_format)
    naming_style = _choose_naming_style()
    auth_mode, browser, cookiefile = _choose_auth(batch or is_playlist_url(url))

    downloader = YtMusicDownloader(
        output_dir=output_dir,
        audio_format=chosen_format,
        quality=quality,
        auth_mode=auth_mode,
        browser=browser,
        cookiefile=cookiefile,
        apple_music=apple_music,
        lyrics=lyrics,
        batch=batch,
    )

    console.print("\n" + "─" * separator_width, style="dim")
    if qualities:
        results = downloader.download_multi_quality(
            url, qualities=qualities, naming_style=naming_style
        )
        if results:
            _show_summary(results)
    else:
        downloader.download(url, naming_style=naming_style)


def _interactive_loop(
    output_dir: str | None = None,
    apple_music: bool = False,
    lyrics: bool = False,
    batch: bool = False,
) -> None:
    """Prompt for settings and process requests until the user exits."""
    active_output = output_dir or config.OUTPUT_DIR
    print_banner(output_dir=active_output)

    # Safe divider width for mobile screens (Termux)
    separator_width = min(console.width or 50, 50)

    while True:
        console.print("\n" + "─" * separator_width, style="dim")
        url = Prompt.ask(
            "[bold cyan]Song or playlist URL[/bold cyan] ([bold red]q[/bold red] to quit)"
        ).strip()

        if url.lower() in ("q", "quit", "exit"):
            console.print(
                "\n[bold green]Exiting DUS YouTube Music Studio Pro. Goodbye![/bold green] 👋\n"
            )
            break

        if not url:
            continue

        _show_preview(url, batch, lyrics, apple_music)
        _download_selection(
            url, active_output, separator_width, batch=batch, apple_music=apple_music, lyrics=lyrics
        )

        console.print("\n")
        download_another = Confirm.ask(
            "[bold cyan]Download another song or playlist?[/bold cyan]",
            default=True,
        )

        if not download_another:
            console.print(
                "\n[bold green]All downloads finished. Enjoy your music![/bold green] 🎧\n"
            )
            break


def run_interactive_session(
    output_dir: str | None = None,
    apple_music: bool = "apple-music" in config.LOCAL_FEATURES,
    lyrics: bool = "lyrics" in config.LOCAL_FEATURES,
    batch: bool = False,
) -> None:
    """Main interactive REPL loop with graceful exit on Ctrl+C."""
    if not check_dependencies():
        sys.exit(1)

    try:
        _interactive_loop(
            output_dir=output_dir, apple_music=apple_music, lyrics=lyrics, batch=batch
        )
    except (KeyboardInterrupt, EOFError):
        console.print("\n\n[bold yellow]Operation cancelled by user. Goodbye![/bold yellow] 👋\n")
        sys.exit(0)
