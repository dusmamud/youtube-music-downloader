# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [1.2.0] - 2026-12-31

### Added
- **Incremental playlists**: Running a playlist link again downloads only missing songs, in one numbered folder.
- **Apple Music and iTunes**: `--apple-music` creates or updates the playlist in Music on macOS or iTunes on Windows.
- **FLAC and Opus for Apple**: Converted automatically to Apple Lossless or AAC for the import. Originals stay unchanged.
- **Automatic fallback**: On Linux, or when Music or iTunes is unavailable, a folder with an `.m3u8` playlist is prepared for manual import.
- **Client fallback**: Single songs switch to the standard YouTube clients when the phone clients get no audio.
- **iPhone steps**: Shown after each import and documented in the usage guide.
- **Plain lyrics**: `--lyrics` embeds matching lyrics from LRCLIB.

### Changed
- Song credits and covers come from the music catalog, never from video frames.
- New downloads without an exact cover match use another edition of the same song, then the artist's picture.

---

## [1.1.0] - 2026-09-12

### Added
- **100% Cookie-Free Android Phone Emulation**: Uses InnerTube mobile player client (`android`, `ios`) with dynamic modern device fingerprints (Pixel 8 Pro, Galaxy S24 Ultra, OnePlus 12, Xiaomi 14, Nothing Phone 2) to bypass desktop web bot-checks and 429 rate limits.
- **Multi-Browser & Cookiefile Fallback**: Added support for selecting browser cookies (`--browser firefox`, `chrome`, `edge`, `brave`, `opera`) or custom Netscape `cookies.txt` files (`--cookies`).
- **Professional Package Architecture**: Modularized into `yt_music_dl/` (`core`, `ui`, `utils`, `cli`) with modern `pyproject.toml` and console script `yt-music-dl`.
- **Automated GitHub CI/CD**: Added GitHub Actions testing workflow for multi-OS (Ubuntu, Windows) across Python 3.10, 3.11, and 3.12.
- **GitHub Open-Source Assets**: Added Issue templates, PR template, `CONTRIBUTING.md`, `SECURITY.md`, and `LICENSE`.

### Changed
- Refactored `downloader.py`, `utils.py`, `config.py`, and `interactive.py` to maintain 100% root-level backward compatibility bridges.
- Silenced benign experimental desktop web warnings (SABR and PO Token skips) for a clean progress terminal experience.

---

## [1.0.0] - 2026-09-11

### Added
- Initial release of YouTube Music Audio Downloader CLI.
- High-quality audio extraction: MP3 (320kbps), M4A, FLAC, and OPUS.
- 1:1 Square Album Artwork cropping and ID3v2.3 metadata embedding.
- Interactive REPL studio dashboard.
- 4-in-1 multi-bitrate transcode engine.
- Filename styling selection: Clean vs Formal.
