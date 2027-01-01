import re


def sanitize_name(text: str, allow_spaces: bool = True) -> str:
    r"""
    Sanitizes string for filenames, removing invalid characters: / \ : * ? " < > |
    """
    cleaned = re.sub(r'[\x00-\x1f\\/*?:"<>|]', "", text)
    if not allow_spaces:
        # Replace spaces, parentheses and commas with hyphen or underscore
        cleaned = re.sub(r"[\s,()]+", "-", cleaned)
        cleaned = re.sub(r"[-_]{2,}", "-", cleaned)
    cleaned = cleaned.strip(" -_")
    return cleaned or "Unknown"


def playlist_folder_name(title: str) -> str:
    """Keep a playlist title in one visible, portable directory component."""
    name = re.sub(r"\s+", " ", sanitize_name(title)).strip(" .")
    if re.match(r"(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", name):
        name = "_" + name
    return name.encode("utf-8")[:255].decode("utf-8", errors="ignore").rstrip(" .") or "Playlist"


def format_filename(
    artist: str,
    title: str,
    quality_tag: str,
    ext: str,
    naming_style: str = "clean",
    prefix: str = "",
) -> str:
    """
    Formats filename according to user preference:
    - 'clean' (Option 1): Artist-Title-320kbps.mp3 (no spaces, hyphens only)
    - 'formal' (Option 2): Artist - Title (320kbps).mp3
    """
    clean = naming_style in ("clean", "1")
    artist = sanitize_name(artist, allow_spaces=not clean)
    title = sanitize_name(title, allow_spaces=not clean)
    name = f"{artist}-{title}" if clean else f"{artist} - {title}"
    suffix = "." + ext.lstrip(".").lower()
    if quality_tag:
        match = re.search(r"\d+", str(quality_tag))
        label = f"{match.group()}kbps" if match else str(quality_tag)
        if clean:
            suffix = "-" + re.sub(r"[ ()]", "", label.lower()) + suffix
        else:
            suffix = f" ({label})" + suffix

    # Shorten only the display name, preserving playlist order, bitrate and extension.
    budget = 255 - len((prefix + suffix).encode("utf-8"))
    name = name.encode("utf-8")[:budget].decode("utf-8", errors="ignore")
    return prefix + name + suffix
