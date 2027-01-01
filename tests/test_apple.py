"""Offline tests for Apple conversion, the portable fallback and cover matching."""

import hashlib
import json
import shutil
import subprocess
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import Mock, patch

import yt_dlp
from mutagen.flac import FLAC, Picture
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from PIL import Image

from yt_music_dl.core import itunes
from yt_music_dl.core.apple_files import discard_copies, export_playlist, importable
from yt_music_dl.core.apple_music import update_music_playlist
from yt_music_dl.core.catalog import SongCatalog, _same_song, _song_parts
from yt_music_dl.core.downloader import YtMusicDownloader, iphone_help, music_app
from yt_music_dl.core.lyrics import embedded_lyrics
from yt_music_dl.core.metadata import embedded_cover, get_square_cover_bytes
from yt_music_dl.core.playlist import source_id


def jpeg() -> bytes:
    """Create a small red JPEG for cover verification."""
    out = BytesIO()
    Image.new("RGB", (40, 40), "red").save(out, "JPEG")
    return out.getvalue()


def pcm(path: Path) -> str:
    """Hash decoded audio samples for lossless conversion comparisons."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-f", "s32le", "-"],
        check=True,
        capture_output=True,
    ).stdout
    return hashlib.sha256(raw).hexdigest()


class TestApple(unittest.TestCase):
    """Verify portable exports and library updates using local audio fixtures."""

    def setUp(self) -> None:
        """Create a temporary library for conversion and import tests."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def song(self, index: int, suffix: str = ".flac") -> Path:
        """Generate a short tagged track with artwork in the test directory."""
        path = self.root / f"{index:02d} - Sóng{suffix}"
        codec = ["-sample_fmt", "s32", "-c:a", "flac"] if suffix == ".flac" else ["-c:a", "libopus"]
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=2:sample_rate=48000"]
            + [*codec, str(path)],
            check=True,
            capture_output=True,
        )
        audio = FLAC(path) if suffix == ".flac" else OggOpus(path)
        audio["title"], audio["artist"] = f"Sóng {index}", "Artist"
        audio["album"], audio["albumartist"] = "Album", "Artist"
        audio["tracknumber"], audio["lyrics"] = str(index), "words"
        audio["source"] = f"https://music.youtube.com/watch?v=video{index}"
        if suffix == ".flac":
            cover = Picture()
            cover.type, cover.mime, cover.data = 3, "image/jpeg", jpeg()
            audio.add_picture(cover)
        audio.save()
        return path

    def test_flac_becomes_identical_lossless_copy(self) -> None:
        """Compare decoded samples and tags after lossless conversion."""
        path = self.song(1)
        before = path.read_bytes()
        [copy] = importable([path])
        audio = MP4(copy)
        self.assertEqual(audio.info.codec, "alac")
        self.assertEqual(pcm(copy), pcm(path))
        self.assertEqual(audio["©nam"], ["Sóng 1"])
        self.assertEqual(audio["trkn"], [(1, 0)])
        self.assertEqual(source_id(copy), "video1")
        self.assertEqual(embedded_lyrics(copy), "words")
        self.assertEqual(embedded_cover(copy), jpeg())
        self.assertEqual(path.read_bytes(), before)
        stamp = copy.stat().st_mtime_ns
        self.assertEqual(importable([path])[0].stat().st_mtime_ns, stamp)

    def test_opus_becomes_aac(self) -> None:
        """Check that Opus produces a compatible AAC copy."""
        [copy] = importable([self.song(1, ".opus")])
        self.assertTrue(MP4(copy).info.codec.startswith("mp4a"))
        self.assertEqual(source_id(copy), "video1")

    def test_copy_is_kept_unless_library_has_its_own(self) -> None:
        """Delete a temporary conversion only after confirming an independent copy."""
        [copy] = importable([self.song(1)])
        discard_copies({copy: None})
        discard_copies({copy: self.root / "missing.m4a"})
        discard_copies({copy: copy})
        self.assertTrue(copy.exists())
        own = self.root / "library.m4a"
        shutil.copy2(copy, own)
        discard_copies({copy: own})
        self.assertFalse(copy.parent.exists())
        self.assertTrue(own.exists())

    def test_music_converts_new_songs_and_cleans_up(self) -> None:
        """Verify that Music receives a converted track and retains its copy."""
        path, own = self.song(1), self.root / "library.m4a"

        def music(
            args: list[str], *, input: str, **kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            """Simulate Music copying an import and reporting the library location."""
            if "set rows" in input:
                return subprocess.CompletedProcess(args, 0, f"ID\t{own}\n", "")
            shutil.copy2(args[5], own)
            return subprocess.CompletedProcess(args, 0, "1 1 PLAYLIST", "")

        # The patch below covers the shared subprocess module, so run ffmpeg first.
        [copy] = importable([path])
        with patch("yt_music_dl.core.apple_music.subprocess.run", side_effect=music):
            self.assertEqual(update_music_playlist("P", [path]), (1, 1, "PLAYLIST"))
        self.assertEqual(MP4(own).info.codec, "alac")
        self.assertFalse(copy.exists())
        self.assertTrue(path.exists())

    def test_export_is_portable(self) -> None:
        """Verify the exported playlist uses portable file references."""
        paths = [self.song(2), self.song(1, ".opus")]
        playlist = export_playlist("Night / Drive", paths)
        lines = playlist.read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], "#EXTM3U")
        self.assertEqual(lines[1], "#EXTINF:2,Artist - Sóng 2")
        self.assertEqual(lines[2::2], ["02 - Sóng.m4a", "01 - Sóng.m4a"])
        for name in lines[2::2]:
            self.assertTrue((playlist.parent / name).is_file())
        self.assertEqual(export_playlist("Night / Drive", paths), playlist)

    def test_itunes_request_and_failure(self) -> None:
        """Validate the iTunes request and propagation of import failures."""
        path = self.song(1)
        importable([path])
        own = self.root / "library.m4a"
        shutil.copy2(self.root / "Apple Music" / "01 - Sóng.m4a", own)

        def powershell(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            """Inspect the iTunes request and write a successful response."""
            data = json.loads(Path(args[args.index("-Request") + 1]).read_text(encoding="utf-8"))
            self.assertEqual((data["name"], data["saved"], data["fresh"]), ("New", "Old", False))
            self.assertEqual(data["songs"][0]["title"], "Sóng 1")
            self.assertTrue(Path(data["songs"][0]["cover"]).is_file())
            Path(args[args.index("-Response") + 1]).write_text(
                json.dumps({"added": 1, "total": 1, "name": "New", "used": [str(own)]})
            )
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch("yt_music_dl.core.itunes.subprocess.run", side_effect=powershell):
            result = itunes.update_itunes_playlist("New", [path], "itunes:Old", "Old")
        self.assertEqual(result, (1, 1, "itunes:New"))
        self.assertFalse((self.root / "Apple Music").exists())
        importable([path])
        failed = subprocess.CompletedProcess([], 1, "", "Class not registered")
        with patch("yt_music_dl.core.itunes.subprocess.run", return_value=failed):
            with self.assertRaisesRegex(RuntimeError, "Class not registered"):
                itunes.update_itunes_playlist("New", [path])
        self.assertTrue((self.root / "Apple Music").exists())

    @unittest.skipUnless(shutil.which("powershell"), "Windows only")
    def test_itunes_script_parses(self) -> None:
        """Check PowerShell syntax on a Windows host."""
        script = self.root / "add.ps1"
        script.write_text(itunes._SCRIPT, encoding="utf-8-sig")
        check = (
            "$e=$null; [void][Management.Automation.Language.Parser]::ParseFile("
            f"'{script}',[ref]$null,[ref]$e); if ($e) {{ $e | Out-String; exit 1 }}"
        )
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", check], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_library_fallback_by_platform(self) -> None:
        """Verify portable export when desktop automation is unavailable."""
        files = Mock(binding={})
        files.paths.return_value = [self.song(1)]
        files.music_target.return_value = ""
        downloader = YtMusicDownloader(output_dir=str(self.root), apple_music=True)
        playlist = self.root / "Apple Music" / "Mix.m3u8"
        with patch("yt_music_dl.core.downloader.music_app", return_value=""):
            self.assertTrue(downloader._update_library("Mix", files))
        self.assertTrue(playlist.is_file())
        shutil.rmtree(playlist.parent)
        for app, name in (("Music", "update_music_playlist"), ("iTunes", "update_itunes_playlist")):
            with (
                patch("yt_music_dl.core.downloader.music_app", return_value=app),
                patch(f"yt_music_dl.core.downloader.{name}", side_effect=RuntimeError("denied")),
            ):
                self.assertFalse(downloader._update_library("Mix", files))
            self.assertTrue(playlist.is_file())
            files.remember.assert_not_called()
            shutil.rmtree(playlist.parent)

    def test_platform_names(self) -> None:
        """Check the library name and sync guidance for each platform."""
        for platform, app in (("darwin", "Music"), ("win32", "iTunes"), ("linux", "")):
            with patch("yt_music_dl.core.downloader.sys.platform", platform):
                self.assertEqual(music_app(), app)
        self.assertIn("Finder", iphone_help("Music"))
        self.assertIn("iTunes", iphone_help("iTunes"))


class TestCoverFallback(unittest.TestCase):
    """Check which releases and portraits can supply missing artwork."""

    def test_release_matching(self) -> None:
        """Accept compatible editions while rejecting unrelated versions."""
        same = [
            ("Sigala", "Just Got Paid (M-22 Remix) [Audio]"),
            ("Sigala, Ella Eyre", "Just Got Paid (feat. French Montana) [M-22 Remix]"),
        ]
        self.assertTrue(_same_song(_song_parts(*same[0]), *same[1]))
        cases = (
            (
                "Calvin Harris",
                "Miracle (Mau P Remix - Official Visualiser)",
                "Miracle (Mau P Extended Remix)",
                True,
            ),
            ("Calvin Harris", "Miracle (Mau P Remix)", "Miracle", False),
            ("Calvin Harris", "Miracle", "Miracle (David Guetta Remix)", False),
            ("Diplo", "On My Mind", "On My Mind (Extended Mix)", True),
            ("Diplo", "On My Mind", "On My Mind (Live)", False),
            ("Diplo", "On My Mind", "On My Mind (Mixed)", False),
        )
        for artist, wanted, found, expected in cases:
            with self.subTest(wanted=wanted, found=found):
                self.assertEqual(_same_song(_song_parts(artist, wanted), artist, found), expected)
        self.assertFalse(
            _same_song(_song_parts("MANT", "No Turning Back"), "Kelis", "No Turning Back")
        )
        self.assertTrue(
            _same_song(
                _song_parts("Tiësto", "Niels van Gogh - Pulverturm (Tiësto's Big Room Remix)"),
                "Niels van Gogh",
                "Pulverturm (Tiësto's Big Room Remix)",
            )
        )

    def test_offline_catalog_falls_through_to_portrait(self) -> None:
        """Allow the artist portrait when release searches fail."""
        square = "https://lh3.googleusercontent.com/a=w120-h120"
        client = Mock()
        client.search.side_effect = [
            RuntimeError("offline"),
            [
                {"artist": "Other", "thumbnails": []},
                {"artist": "FISHER", "thumbnails": [{"url": square, "width": 120, "height": 120}]},
            ],
        ]
        catalog = SongCatalog()
        catalog.client = client
        with patch("yt_music_dl.core.catalog.requests.get", side_effect=OSError):
            urls = list(catalog.fallback_art("FISHER", "Song", 100))
        self.assertEqual(urls[0][-1], square)

    def test_only_new_downloads_use_the_fallback(self) -> None:
        """Limit secondary artwork searches to requests with a catalog."""
        catalog = Mock()
        catalog.fallback_art.return_value = iter([["bad"], ["good"]])
        info = {"track": "Song", "artist": "Artist", "duration": 100}
        with (
            patch("yt_music_dl.core.metadata.apple_art_urls", return_value=[]),
            patch(
                "yt_music_dl.core.metadata._fetch_cover",
                side_effect=lambda urls: b"image" if urls == ["good"] else None,
            ),
        ):
            self.assertIsNone(get_square_cover_bytes(info))
            self.assertEqual(get_square_cover_bytes(info, catalog=catalog), b"image")


class TestClientFallback(unittest.TestCase):
    """Exercise player selection after an unavailable format error."""

    def attempt(self, **kwargs: object) -> tuple[bool, list[bool]]:
        """Record which clients are tried during one simulated request."""
        phone = []

        def extract(ydl: yt_dlp.YoutubeDL, url: str, download: bool) -> dict[str, Any]:
            """Simulate a format error for the phone client only."""
            clients = ydl.params["extractor_args"]["youtube"]["player_client"]
            phone.append("android" in clients)
            if phone[-1]:
                raise yt_dlp.utils.DownloadError("Requested format is not available")
            return {"title": "Song", "formats": []}

        with TemporaryDirectory() as root, patch.object(yt_dlp.YoutubeDL, "extract_info", extract):
            downloader = YtMusicDownloader(
                output_dir=root, dry_run=True, max_retries=1, retry_delay=0, **kwargs
            )
            return downloader.download("https://music.youtube.com/watch?v=x"), phone

    def test_switches_once_to_standard_clients(self) -> None:
        """Retry an unavailable default format with standard clients once."""
        self.assertEqual(self.attempt(), (True, [True, False]))

    def test_explicit_clients_are_respected(self) -> None:
        """Keep the user's client selection after an unavailable format error."""
        self.assertEqual(self.attempt(player_clients=["android"]), (False, [True]))


if __name__ == "__main__":
    unittest.main()
