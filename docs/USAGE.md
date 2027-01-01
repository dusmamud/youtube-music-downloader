# 📖 Comprehensive Usage & CLI Reference

This guide provides an in-depth reference for using **YouTube Music Audio Downloader CLI**, covering interactive studio workflows, CLI arguments, multi-quality generation, authentication, and Python programmatic integration.

---

## Table of Contents
- [Quick Start](#quick-start)
- [1. Interactive Studio Mode](#1-interactive-studio-mode)
  - [Workflow Steps](#workflow-steps)
- [2. CLI Command Line Interface](#2-cli-command-line-interface)
  - [CLI Flags Reference Table](#cli-flags-reference-table)
- [3. Practical Recipes & Examples](#3-practical-recipes--examples)
  - [A. High-Quality 320kbps MP3](#a-high-quality-320kbps-mp3)
  - [B. 4-in-1 Multi-Bitrate Batch Generation](#b-4-in-1-multi-bitrate-batch-generation)
  - [C. Lossless FLAC or Studio OPUS](#c-lossless-flac-or-studio-opus)
  - [D. Downloading Entire Playlists / Albums](#d-downloading-entire-playlists--albums)
  - [E. Inspecting Available Audio Streams (`-F`)](#e-inspecting-available-audio-streams--f)
  - [F. Authenticating with Browser Cookies or cookies.txt](#f-authenticating-with-browser-cookies-or-cookiestxt)
  - [G. Custom Output Directory](#g-custom-output-directory)
  - [H. Testing Downloads with Dry-Run Mode](#h-testing-downloads-with-dry-run-mode)
- [4. Filename Naming Schemes](#4-filename-naming-schemes)
- [5. Programmatic Python API](#5-programmatic-python-api)
- [6. Shell Scripting & Automation](#6-shell-scripting--automation)

---

## Quick Start

Launch the interactive studio dashboard without any parameters:

```powershell
python main.py
# Or if installed via pip (dus-yt-music-dl or yt-music-dl)
dus-yt-music-dl
```

---

## 1. Interactive Studio Mode

When launched with no arguments (or with `-i`), the tool presents an interactive CloudCode-style terminal dashboard:

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│  ██████╗  ██╗   ██╗ ███████╗                                                │
│  ██╔══██╗ ██║   ██║ ██╔════╝                                                │
│  ██║  ██║ ██║   ██║ ███████╗                                                │
│  ██║  ██║ ██║   ██║ ╚════██║                                                │
│  ██████╔╝ ╚██████╔╝ ███████║                                                │
│  ╚═════╝   ╚═════╝  ╚══════╝                                                │
│                                                                             │
│  🎵 DUS YouTube Music Studio Pro CLI | Android Phone Emulation              │
│  (Cookie-Free) • 1:1 Square Art                                             │
│  Output Destination: downloads                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### Workflow Steps:
1. **Enter URL**: Paste any YouTube Music track or playlist link.
2. **Track Inspector**: Displays metadata card (Track Title, Artist/Channel, Duration, Source URL).
3. **Select Format**:
   - `[1] MP3` — Universal compatibility.
   - `[2] M4A` — Apple AAC standard.
   - `[3] FLAC` — Uncompressed lossless PCM.
   - `[4] OPUS` — Next-gen high efficiency audio.
4. **Select Quality / Bitrate**:
   - Single bitrate (e.g. `320k`, `256k`, `192k`, `128k`).
   - Or **ALL 4 QUALITIES** (e.g. `5` or `1,2,3,4`) to generate all 4 files simultaneously in one download pass.
5. **Select Filename Style**:
   - `[1] Clean / Safe` — `Artist-Title-320kbps.mp3` (No spaces, cross-platform filesystem safe).
   - `[2] Formal` — `Artist - Title (320kbps).mp3`.
6. **Select Device & Authentication Mode**:
   - `[1]` Cookie-free mode uses automatic player selection for playlists and Android phone emulation for single songs.
   - `[2-4] Browser Cookies` (Firefox, Chrome, Edge).
   - `[5] cookies.txt` custom file path.
7. **Repeat Prompt**: Asks *"Would you like to download another song?"* upon completion.

---

## 2. CLI Command Line Interface

You can pass command-line arguments directly for automated scripts or single commands:

```bash
python main.py [URL] [OPTIONS]
```

### CLI Flags Reference Table

| Flag | Long Argument | Type | Default | Description |
|---|---|---|---|---|
| `-i` | `--interactive` | Flag | `False` | Launch interactive REPL dashboard. |
| `-f` | `--format` | Choice | `mp3` | Target audio format: `mp3`, `m4a`, `flac`, `opus`. |
| `-q` | `--quality` | String | `best` | Bitrate or quality preset: `best`, `medium`, `low`, `320`, `256`, `192`, `128`. |
| `-m` | `--multi-quality` | Flag | `False` | 4-in-1 multi-quality download (downloads once, transcodes 4 files locally). |
| | `--qualities` | String | `320k,256k,192k,128k` | Custom comma-separated bitrates for `-m`. |
| `-n` | `--naming-style` | Choice | `clean` | Filename format: `clean` (hyphens) or `formal` (standard spaces/brackets). |
| `-F` | `--list-formats` | Flag | `False` | Inspect and print available audio stream table without downloading. |
| `-b` | `--batch` | Flag | `False` | Force playlist mode for mixed links. Playlist links are detected automatically. |
| | `--dry-run` | Flag | `False` | Simulate extraction and print track info without writing files to disk. |
| `-a` | `--auth-mode` | Choice | `android` | Auth mode: `android` (cookie-free), `browser`, `cookiefile`. |
| `-B` | `--browser` | Choice | None | Browser for cookie extraction: `firefox`, `chrome`, `edge`, `brave`. |
| `-C` | `--cookies` | Path | None | Path to Netscape `cookies.txt` file. |
| | `--apple-music` | Flag | Off | Add playlists to Music (macOS) or iTunes (Windows). Elsewhere, prepare a folder to import. |
| | `--lyrics` | Flag | Off | Look up missing lyrics by title and artist on LRCLIB. |
| | `--client` | String | Automatic for playlists, `android,ios` for songs | Override the player clients with a comma-separated list. |
| | `--no-cookies` | Flag | `False` | Explicitly enforce zero-cookie mode. |
| `-o` | `--output` | Path | `downloads/` | Destination folder for downloaded files. |

---

## 3. Practical Recipes & Examples

### A. High-Quality 320kbps MP3
```powershell
python main.py "https://music.youtube.com/watch?v=YOUR_OWN_TRACK_ID" -f mp3 -q 320k
```

### B. 4-in-1 Multi-Bitrate Batch Generation
Generates `320kbps`, `256kbps`, `192kbps`, and `128kbps` versions in one network request:
```powershell
python main.py "https://music.youtube.com/watch?v=YOUR_OWN_TRACK_ID" -m
```
Custom bitrates:
```powershell
python main.py "https://music.youtube.com/watch?v=YOUR_OWN_TRACK_ID" -m --qualities "320k,128k,64k"
```

### C. Lossless FLAC or Studio OPUS
```powershell
# FLAC Uncompressed
python main.py "https://music.youtube.com/watch?v=YOUR_OWN_TRACK_ID" -f flac

# High-Efficiency Native OPUS (~141kbps)
python main.py "https://music.youtube.com/watch?v=YOUR_OWN_TRACK_ID" -f opus
```

### D. Downloading Entire Playlists / Albums
Paste a playlist URL in interactive mode or pass it directly to the CLI. A song link with both `v` and `list` selects a single song. Add `--batch` to include its playlist or radio mix.

```powershell
python main.py "https://music.youtube.com/playlist?list=YOUR_PLAYLIST_ID"
```

For a playlist called *Night Drive*, the default output looks like this.

```text
downloads/Night Drive/
  01 - Artist-One-Song-A-320kbps.mp3
  02 - Artist-Two-Song-B-320kbps.mp3
```

Each file includes its playlist position and the available song details. The original album name takes priority, with the song title as a fallback. The downloader embeds each song’s square cover without leaving image files in the folder. If a cover is unavailable, it warns you and keeps the audio with text tags. Multi-quality mode places all selected bitrates in this same folder.

For each new track, the downloader looks up the video ID in the public YouTube Music catalog using `ytmusicapi`. When the entry is a video, it checks for a linked song or searches by title and artist. It checks artist identity, version and duration before accepting a search result. If there is no exact match, a new download uses the cover of another edition of the same song, such as its extended mix, and then the artist’s square profile picture. A different remix or a live version never counts as the same song. It never crops video frames. Existing playlist files with missing artwork or the playlist name as their album are checked on repeat runs. They keep their paths, track numbers, source IDs and existing lyrics. A failed lookup leaves the file available for another attempt.

#### Updating a playlist

Run the same link again with the same output folder, format and bitrate. The downloader reads the YouTube IDs embedded in the files before requesting streams. Existing songs are skipped even if their playlist positions changed. A new bitrate or a missing file is downloaded on demand. Leave the bitrate suffix in filenames so that different encodings stay distinguishable.

#### Apple Music, iTunes and iPhone

Add `--apple-music` to a playlist download:

```sh
yt-music-dl "https://music.youtube.com/playlist?list=YOUR_PLAYLIST_ID" -f flac --apple-music
```

| Computer | What happens |
| :--- | :--- |
| macOS | Creates or updates the playlist in Music. The Mac may ask to let your terminal control Music. |
| Windows | Creates or updates the playlist in iTunes, which must be installed. Apple’s newer Apple Music app for Windows cannot be automated, so it uses the fallback below. |
| Linux, Android | Apple makes no iTunes for these systems, so the fallback below is always used. |

Music and iTunes cannot import FLAC or Opus. FLAC songs are converted to Apple Lossless with identical audio, and Opus songs to 256 kbps AAC. Your originals are not changed. The converted copy is removed once Music or iTunes has its own.

**Automatic fallback.** If Music or iTunes is missing or refuses the import, the downloader creates an `Apple Music` folder inside the playlist folder, with compatible songs and an `.m3u8` playlist. Copy it to a Mac or Windows PC if needed, then choose **File → Library → Import Playlist** and select the `.m3u8` file. When Music or iTunes was expected to work, the command also exits with an error so you can retry.

**Get the songs on your iPhone.** Apple provides no way for other programs to start a sync, so this last step is yours:

- **With a cable:** connect the iPhone. On a Mac, open Finder, select the iPhone, then **Music → Sync**. On Windows, use the iPhone’s page in iTunes or the Apple Devices app. An iPhone syncs music with one computer at a time, and syncing with a different one replaces the music synced before.
- **Without a cable:** with an Apple Music or iTunes Match subscription, turn on **Sync Library** in Music on the computer and in **Settings → Apps → Music** on the iPhone. Cable syncing of music is unavailable while this is on.

The playlist uses the original YouTube title. The downloader makes no changes to device sync settings. Use `--no-apple-music` for files only. Python callers can opt in with `YtMusicDownloader(apple_music=True)`.

For a linked Music playlist, the downloader checks embedded source IDs before matching by title, artist and duration. It updates previously imported copies with repaired song details and appends missing entries. It keeps one copy per song even for multi-quality exports. A retry can repair an interrupted import without fetching the same audio again. Removing or reordering songs on YouTube does not delete or reorder existing files or Music entries. A hidden `.yt-music-playlists.json` in the output directory remembers the YouTube playlist ID, its original folder, and the Music playlist ID after a successful import. Keep this file with your downloads. If the YouTube title changes, subsequent runs reuse the original folder and update the linked Music playlist. A custom title you set in Music is preserved.

#### Plain lyrics and local Music imports

```sh
yt-music-dl "https://music.youtube.com/playlist?list=YOUR_PLAYLIST_ID" --lyrics --apple-music
```

With `--lyrics`, the downloader sends the song title and artist to [LRCLIB](https://lrclib.net/docs) for files missing lyrics. It checks track duration and credits locally and uses the album to resolve conflicting versions. Unavailable or uncertain matches leave the file unchanged. Use this option for material you have permission to download and tag.

The downloader embeds plain text in MP3, M4A, FLAC and Opus files. Running the same playlist again can fill missing lyrics on existing files without another audio download. With both flags, matching Mac Music tracks also get missing custom lyrics. Existing lyrics are preserved. This does not enable timed highlighting. In Music on Mac, open a song’s **Get Info → Lyrics** to check the result.

The flags work with `--interactive` too. To enable them by default in an editable checkout, create a private `.yt-music-dl.local` file beside `pyproject.toml` with one feature per line, `lyrics` and/or `apple-music`. Use `--no-lyrics` and `--no-apple-music` to turn them off for one run. Never share this settings file or the download index.

### E. Inspecting Available Audio Streams (`-F`)
Print available audio streams, formats, codecs, bitrates, sample rates, and approximate sizes:
```powershell
python main.py "https://music.youtube.com/watch?v=YOUR_OWN_TRACK_ID" -F
```

Output:
```text
Available Audio Formats:
Format ID  Extension  Audio Codec  Bitrate / ABR  Sample Rate  Filesize Approx
251        webm       opus         141 kbps       48000 Hz     3.24 MB
140        m4a        mp4a.40.2    129 kbps       44100 Hz     2.98 MB
250        webm       opus         70 kbps        48000 Hz     1.62 MB
249        webm       opus         50 kbps        48000 Hz     1.15 MB
```

### F. Authenticating with Browser Cookies or cookies.txt
For age-gated or private playlist items:
```powershell
# Using Firefox cookies:
python main.py "https://music.youtube.com/watch?v=..." --browser firefox

# Using exported cookies.txt:
python main.py "https://music.youtube.com/watch?v=..." --cookies "C:\path\to\cookies.txt"
```

### G. Custom Output Directory
```powershell
python main.py "https://music.youtube.com/watch?v=..." -o "D:\MyMusic\Favorites"
```

### H. Testing Downloads with Dry-Run Mode
Test connectivity, metadata parsing, and track validation without downloading or modifying disk:
```powershell
python main.py "https://music.youtube.com/watch?v=dQw4w9WgXcQ" --dry-run
```

---

## 4. Filename Naming Schemes

You can customize the naming pattern using `-n` or `--naming-style`:

| Scheme | Example Output | Notes |
|---|---|---|
| `clean` *(Default)* | `Artist-Track-Title-320kbps.mp3` | Cross-platform safe, no spaces, hyphens for separators. Ideal for media servers, car stereos, and Linux systems. |
| `formal` | `Artist - Track Title (320kbps).mp3` | Traditional music player display format with clean spaces and parentheses. |

---

## 5. Programmatic Python API

You can import and use `YtMusicDownloader` in your own Python projects:

```python
from yt_music_dl import YtMusicDownloader

# Initialize downloader instance
downloader = YtMusicDownloader(
    output_dir="./my_downloads",
    audio_format="mp3",
    quality="320k",
    auth_mode="android",  # Android InnerTube client profile
)

# Download single track
url = "https://music.youtube.com/watch?v=YOUR_OWN_TRACK_ID"
success = downloader.download(url, naming_style="clean")

# Or download 4-in-1 multi-bitrate package
results = downloader.download_multi_quality(
    url,
    qualities=["320k", "256k", "192k", "128k"],
    naming_style="formal",
)

for item in results:
    print(f"Downloaded: {item['filename']} ({item['quality']}, {item['size_mb']:.2f} MB)")
```

---

## 6. Shell Scripting & Automation

### PowerShell (Download a list of URLs from a text file):
```powershell
Get-Content urls.txt | ForEach-Object {
    if ($_ -match "^https?://") {
        python main.py $_.Trim() -f mp3 -q 320k
    }
}
```

### Bash / Linux:
```bash
while IFS= read -r url || [ -n "$url" ]; do
    [[ -z "$url" || "$url" =~ ^# ]] && continue
    python3 main.py "$url" -f mp3 -q 320k
done < urls.txt
```
