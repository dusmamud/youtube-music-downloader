from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from yt_music_dl import config
from yt_music_dl.utils.system import console
from yt_music_dl.utils.updater import check_for_updates, display_update_notification


def print_banner(output_dir: str | None = None) -> None:
    """Display the output directory, application banner and available update."""
    active_dir = output_dir or config.OUTPUT_DIR
    storage_tag = ""
    if config.is_termux_environment():
        storage_tag = " [bold green]• Android Storage[/bold green]"

    banner_text = (
        "[bold cyan]██████╗  ██╗   ██╗ ███████╗[/bold cyan]\n"
        "[bold cyan]██╔══██╗ ██║   ██║ ██╔════╝[/bold cyan]\n"
        "[bold magenta]██║  ██║ ██║   ██║ ███████╗[/bold magenta]\n"
        "[bold magenta]██║  ██║ ██║   ██║ ╚════██║[/bold magenta]\n"
        "[bold white]██████╔╝ ╚██████╔╝ ███████║[/bold white]\n"
        "[bold white]╚═════╝   ╚═════╝  ╚══════╝[/bold white]\n\n"
        "[bold yellow]🎵 DUS YouTube Music Studio Pro CLI[/bold yellow] "
        "| [dim]Android Client Profile • 1:1 Square Art[/dim]\n"
        f"[dim]Output Destination: {active_dir}{storage_tag}[/dim]\n"
        "[dim yellow]⚖️  Notice: For personal archival "
        "of your own content & CC media only.[/dim yellow]"
    )
    console.print(Panel(banner_text, border_style="cyan", padding=(1, 2)))

    # Quick fail-safe PyPI update check
    new_version = check_for_updates()
    if new_version:
        display_update_notification(new_version)


def display_preview_card(info: dict) -> None:
    """Show track details or a playlist summary before prompting for options."""
    if not info:
        return

    title = info.get("title", "Unknown Title")
    uploader = info.get("uploader") or info.get("channel") or info.get("artist") or "Unknown Artist"
    duration = info.get("duration")
    formatted_duration = (
        f"{int(duration // 60)}:{int(duration % 60):02d}" if duration else "Unknown"
    )

    table = Table(show_header=False, box=None, padding=(0, 1))
    table.add_column("Key", style="bold cyan", width=12)
    table.add_column("Val", style="bold white")

    if "entries" in info:
        count = info.get("playlist_count") or len(info["entries"])
        table.add_row("Playlist", escape(title))
        table.add_row("Tracks", str(count))
        console.print(
            Panel(table, title="[bold green]Playlist Identified[/bold green]", border_style="green")
        )
        return

    table.add_row("🎵 Title", escape(title))
    table.add_row("🎤 Artist", uploader)
    table.add_row("⏱️ Duration", formatted_duration)
    table.add_row("🔗 URL", info.get("webpage_url") or info.get("url", ""))

    console.print(
        Panel(table, title="[bold green]Track Identified[/bold green]", border_style="green")
    )


def display_formats_table(formats: list, title: str = "Available Audio Formats") -> None:
    """
    Renders a formatted table of audio formats using Rich.
    """
    table = Table(title=title, show_header=True, header_style="bold magenta")
    table.add_column("Format ID", style="cyan", width=12)
    table.add_column("Extension", style="green", width=10)
    table.add_column("Audio Codec", style="yellow", width=16)
    table.add_column("Bitrate / ABR", justify="right", style="white", width=14)
    table.add_column("Sample Rate", justify="right", style="white", width=12)
    table.add_column("Filesize Approx", justify="right", style="blue", width=16)

    for fmt in formats:
        # We only display actual audio streams
        acodec = fmt.get("acodec")
        if (
            (fmt.get("vcodec") == "none" or fmt.get("resolution") == "audio only")
            and acodec
            and acodec != "none"
        ):
            fid = str(fmt.get("format_id", "N/A"))
            ext = str(fmt.get("ext", "N/A"))
            acodec_str = str(acodec)
            abr = f"{int(fmt['abr'])} kbps" if fmt.get("abr") else "N/A"
            asr = f"{fmt['asr']} Hz" if fmt.get("asr") else "N/A"
            filesize = fmt.get("filesize") or fmt.get("filesize_approx")
            if filesize:
                size_str = f"{filesize / (1024 * 1024):.2f} MB"
            else:
                size_str = "Unknown"

            table.add_row(fid, ext, acodec_str, abr, asr, size_str)

    console.print(table)
