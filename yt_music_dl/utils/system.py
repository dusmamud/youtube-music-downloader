import os
import shutil
from importlib import import_module
from pathlib import Path

from rich.console import Console
from rich.panel import Panel

console = Console()


def log_info(msg: str) -> None:
    """Print an informational message to the console."""
    console.print(f"[bold cyan][INFO][/bold cyan] {msg}")


def log_success(msg: str) -> None:
    """Report a completed operation in green."""
    console.print(f"[bold green][SUCCESS][/bold green] {msg}")


def log_warning(msg: str) -> None:
    """Report a recoverable issue in yellow."""
    console.print(f"[bold yellow][WARNING][/bold yellow] {msg}")


def log_error(msg: str) -> None:
    """Report a failed operation in red."""
    console.print(f"[bold red][ERROR][/bold red] {msg}")


_YTDLP_HELP = (
    "[bold red]yt-dlp Python package is not installed![/bold red]\n\n"
    "Install it using:\n"
    "[bold green]pip install -U yt-dlp[/bold green]"
)
_FFMPEG_HELP = (
    "[bold red]ffmpeg executable was not found on your system PATH![/bold red]\n\n"
    "ffmpeg is required for audio conversion (mp3, "
    "flac, opus, m4a) and thumbnail embedding.\n\n"
    "Install via winget (Windows):\n"
    "[bold green]winget install Gyan.FFmpeg[/bold green]\n\n"
    "Or download from: https://www.gyan.dev/ffmpeg/builds/"
)
_NODE_HELP = (
    "[bold red]Node.js runtime was not found on your system PATH![/bold red]\n\n"
    "Node.js is used by yt-dlp to solve YouTube JS challenge tokens and signatures.\n\n"
    "Install via winget:\n"
    "[bold green]winget install OpenJS.NodeJS[/bold green]\n\n"
    "Or download from: https://nodejs.org"
)


def _missing_dependency(name: str, instructions: str) -> None:
    """Show installation guidance for one missing dependency."""
    console.print(Panel.fit(instructions, title=f"Missing Dependency: {name}", border_style="red"))


def check_dependencies() -> bool:
    """Report every missing runtime dependency and return whether all are available."""
    all_ok = True
    try:
        import_module("yt_dlp")
    except ImportError:
        all_ok = False
        _missing_dependency("yt-dlp", _YTDLP_HELP)
    if not shutil.which("ffmpeg"):
        all_ok = False
        _missing_dependency("ffmpeg", _FFMPEG_HELP)
    if not shutil.which("node"):
        all_ok = False
        _missing_dependency("Node.js", _NODE_HELP)
    return all_ok


def detect_available_browsers() -> list[str]:
    """
    Detects which supported web browsers are likely installed on this Windows system.
    """
    detected = []
    local_app_data = Path(os.getenv("LOCALAPPDATA", ""))
    app_data = Path(os.getenv("APPDATA", ""))

    paths = {
        "firefox": app_data / "Mozilla" / "Firefox" / "Profiles",
        "chrome": local_app_data / "Google" / "Chrome" / "User Data",
        "edge": local_app_data / "Microsoft" / "Edge" / "User Data",
        "brave": local_app_data / "BraveSoftware" / "Brave-Browser" / "User Data",
        "opera": app_data / "Opera Software" / "Opera Stable",
        "vivaldi": local_app_data / "Vivaldi" / "User Data",
    }

    for browser, b_path in paths.items():
        if b_path.exists():
            detected.append(browser)

    return detected or ["firefox"]


def handle_cookie_error_suggestion(
    browser_name: str = "firefox", cookie_file: str | None = None
) -> None:
    """
    Provides context-aware help based on browser or file-based cookie extraction failures.
    """
    browser_label = (browser_name or "Browser").capitalize()

    if cookie_file:
        content = (
            "[bold yellow]Could not read cookies file "
            f"at:[/bold yellow] [white]{cookie_file}[/white]\n\n"
            "• Ensure the file exists, is formatted as a "
            "standard Netscape/Mozilla cookies.txt file,\n"
            "  and is not locked by another process."
        )
    elif browser_name.lower() in ("chrome", "edge"):
        content = (
            f"[bold yellow]Failed to read cookies from {browser_label}![/bold yellow]\n\n"
            "1. [bold white]Windows App-Bound "
            "Encryption:[/bold white] Recent versions of Chrome/Edge\n"
            "   encrypt cookies so external scripts cannot read them directly.\n"
            "2. [bold green]Recommended Fix:[/bold green]\n"
            "   • Use [bold cyan]Firefox[/bold cyan] (unaffected by App-Bound encryption), OR\n"
            "   • Export cookies to a [bold cyan]cookies.txt[/bold cyan] "
            "using an extension like 'Get cookies.txt LOCALLY',\n"
            "   • Or rely on [bold green]Android Phone "
            "Emulation[/bold green] (which requires NO cookies at all!)."
        )
    else:
        content = (
            f"[bold yellow]Failed to load browser cookies from {browser_label}![/bold yellow]\n\n"
            f"1. [bold white]{browser_label} is currently open & "
            "locking the sqlite cookie database.[/bold white]\n"
            f"   → Please [bold green]close {browser_label}[/bold green] "
            "completely and try again.\n"
            "2. Profile is stored in a custom non-standard directory.\n"
            "3. Switch to default [bold green]Android Emulation (No Cookies Needed)[/bold green]."
        )

    console.print(
        Panel.fit(
            content,
            title=f"Cookie Extraction Help ({browser_label})",
            border_style="yellow",
        )
    )
