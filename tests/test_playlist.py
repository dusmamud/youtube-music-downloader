"""Offline playlist tests using yt-dlp's real processing chain and silent WAV data."""

import base64
import json
import subprocess
import unittest
import wave
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import MagicMock, patch

import yt_dlp
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from PIL import Image
from requests import Response, Timeout

from yt_music_dl.cli import main
from yt_music_dl.core.apple_music import update_music_playlist
from yt_music_dl.core.catalog import SongCatalog, clean_video
from yt_music_dl.core.downloader import YtMusicDownloader, is_playlist_url
from yt_music_dl.core.lyrics import embedded_lyrics, fill_missing_lyrics, match_lyrics
from yt_music_dl.core.metadata import embedded_cover, get_square_cover_bytes
from yt_music_dl.core.playlist import source_id
from yt_music_dl.ui.interactive import _interactive_loop, fetch_track_preview

PLAYLIST_URL = "https://music.youtube.com/playlist?list=PLtest"
COLORS = [(255, 0, 0), (0, 0, 255)]


def write_silence(filename: str, info: dict, **kwargs: object) -> tuple[bool, bool]:
    """Supply a short silent WAV to the real postprocessing chain."""
    with wave.open(str(filename), "wb") as audio:
        audio.setparams((1, 2, 44100, 0, "NONE", ""))
        audio.writeframes(bytes(8820))
    return True, True


def response_with(content: bytes) -> Response:
    """Build a successful HTTP response containing the fixture bytes."""
    response = Response()
    response.status_code = 200
    response._content = content
    return response


def fetch_cover(url: str, **kwargs: object) -> Response:
    """Generate a square image in the track's expected color."""
    image = BytesIO()
    Image.new("RGB", (40, 40), COLORS[int(url[-1]) % 2]).save(image, format="PNG")
    return response_with(image.getvalue())


def make_track(i: int) -> dict:
    """Build a synthetic track with distinct source, artist and album tags."""
    return {
        "id": str(i),
        "title": f"Video {i}",
        "track": f"Song {i}.1",
        "artists": [f"Artist {i}"],
        "album": f"Album {i}",
        "album_artist": f"Group {i}",
        "release_year": 2020 + i,
        "genre": "Jazz",
        "url": f"https://example.invalid/{i}.wav",
        "webpage_url": f"https://music.youtube.com/watch?v={i}",
        "thumbnails": [{"url": f"https://lh3.googleusercontent.com/cover/{i}"}],
        "ext": "wav",
        "vcodec": "none",
        "acodec": "pcm_s16le",
        "extractor": "fixture",
        "extractor_key": "Fixture",
    }


class TestPlaylist(unittest.TestCase):
    """Exercise playlist processing using generated audio and local service fixtures."""

    def setUp(self) -> None:
        """Isolate the output folder and supply local playlist and artwork fixtures."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.playlist = {
            "_type": "playlist",
            "title": "Night / Drive: 100%",
            "id": "PLtest",
            "extractor": "fixture",
            "extractor_key": "Fixture",
            "entries": [make_track(0), make_track(1), make_track(0)],
        }

        def extract(ydl: yt_dlp.YoutubeDL, url: str, download: bool) -> dict[str, Any]:
            """Process a fresh copy of the playlist through yt-dlp."""
            self.opts = ydl.params
            return ydl.process_ie_result(deepcopy(self.playlist), download=download)

        for mock in (
            patch.object(yt_dlp.YoutubeDL, "extract_info", extract),
            patch.object(yt_dlp.YoutubeDL, "dl", side_effect=write_silence),
            patch("yt_music_dl.core.metadata.requests.get", side_effect=fetch_cover),
            patch("yt_music_dl.core.downloader.trigger_android_media_scan"),
            patch("yt_music_dl.core.downloader.music_app", return_value="Music"),
            patch("yt_music_dl.core.catalog.SongCatalog.fallback_art", return_value=[]),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def downloader(self, **kwargs: object) -> YtMusicDownloader:
        """Create a downloader rooted in this test's temporary directory."""
        return YtMusicDownloader(output_dir=str(self.root), max_retries=1, **kwargs)

    def assert_cover(self, data: bytes, index: int) -> None:
        """Verify the embedded cover matches the track's color."""
        with Image.open(BytesIO(data)) as img:
            self.assertEqual(img.size, (40, 40))
            self.assertEqual(img.format, "JPEG")
            for actual, expected in zip(img.getpixel((0, 0)), COLORS[index]):
                self.assertLess(abs(actual - expected), 5)

    def test_video_cleanup_preserves_versions_and_multilingual_titles(self) -> None:
        """Keep version details and non-English titles when removing video labels."""
        self.assertEqual(
            clean_video("Example", "EXAMPLE - Habibi (Prod. Someone)"), ("EXAMPLE", "Habibi")
        )
        self.assertEqual(
            clean_video("Mr Example", "Example – Song ft Guest ( Official Music Video )"),
            ("Example, Guest", "Song"),
        )
        self.assertEqual(
            clean_video("Artist", "أغنية (Instrumental) [Clip officiel]"),
            ("Artist", "أغنية (Instrumental)"),
        )
        self.assertEqual(clean_video("Artist", "Track (Live)"), ("Artist", "Track (Live)"))

    def test_no_video_frames_even_if_square_or_only_image(self) -> None:
        """Reject video thumbnails even when the image is square."""
        url = "https://i.ytimg.com/vi/fake/maxresdefault.jpg"
        with patch("yt_music_dl.core.metadata.requests.get") as get:
            self.assertIsNone(
                get_square_cover_bytes(
                    {
                        "thumbnail": url,
                        "thumbnails": [
                            {"url": url, "width": 720, "height": 720},
                            {"url": "https://lh3.googleusercontent.com.example.invalid/0"},
                        ],
                    }
                )
            )
            get.assert_not_called()
            image = BytesIO()
            Image.new("RGB", (60, 40)).save(image, format="JPEG")
            get.return_value = response_with(image.getvalue())
            self.assertIsNone(get_square_cover_bytes(make_track(0)))

    def test_catalog_matches_exact_entry_and_rejects_other_versions(self) -> None:
        """Resolve the requested entry without substituting another version."""
        catalog = SongCatalog()
        video = {
            "title": "Song",
            "artists": [{"name": "Artist", "id": "A"}],
            "length": "3:17",
            "videoId": "0123456789a",
            "videoType": "MUSIC_VIDEO_TYPE_OMV",
        }
        song = dict(
            video,
            videoType="MUSIC_VIDEO_TYPE_ATV",
            album={"name": "Record"},
            videoId="0123456789b",
            duration_seconds=180,
            thumbnails=make_track(1)["thumbnails"],
        )
        info = {"id": video["videoId"], "title": "Artist - Song (Official Video)"}
        with patch("yt_music_dl.core.catalog.YTMusic") as constructor:
            client = constructor.return_value
            client.get_watch_playlist.return_value = {
                "tracks": [dict(video, videoId="wrong"), video]
            }
            client.search.return_value = [
                dict(song, album={"name": "Other"}, artists=[{"name": "Artist", "id": "B"}]),
                dict(song, album={"name": "Remix"}),
                dict(song, album={"name": "Live"}, title="Song (Live)", duration_seconds=197),
                dict(song, album={"name": "Long"}, duration_seconds=600),
            ]
            unmatched = catalog.resolve(info)
            self.assertEqual(unmatched["track"], "Song")
            self.assertFalse(unmatched["thumbnails"])
            client.search.return_value.append(song)
            another = SongCatalog()
            result = another.resolve(info)
            self.assertEqual(result["id"], video["videoId"])
            self.assertEqual(result["album"], "Record")
            self.assertEqual(result["thumbnails"], song["thumbnails"])
            self.assertEqual(another.resolve(info), result)
            self.assertEqual(client.search.call_count, 2)
            client.get_watch_playlist.return_value = {"tracks": [dict(video, counterpart=song)]}
            self.assertEqual(SongCatalog().resolve(info)["album"], "Record")
            self.assertEqual(client.search.call_count, 2)

    def test_repair_on_skip_preserves_lyrics_and_original_source(self) -> None:
        """Retain user lyrics and the original source when repairing a skipped track."""
        from mutagen.id3 import TALB, TIT2, USLT

        self.playlist["entries"] = [make_track(0)]
        self.assertTrue(self.downloader().download(PLAYLIST_URL))
        path = next(self.root.rglob("*.mp3"))
        tags = ID3(path)
        tags.add(TALB(encoding=3, text=[self.playlist["title"]]))
        tags.add(TIT2(encoding=3, text=["Artist - Song (Official Video)"]))
        tags.add(USLT(encoding=3, lang="und", text="Local text"))
        tags.save(path, v2_version=3)
        with (
            patch.object(yt_dlp.YoutubeDL, "dl") as download,
            patch.object(SongCatalog, "resolve", return_value=make_track(1)) as lookup,
        ):
            self.assertTrue(self.downloader().download(PLAYLIST_URL))
            self.assertEqual(str(ID3(path)["TIT2"]), "Song 1.1")
            self.assertEqual(embedded_lyrics(path), "Local text")
            self.assertEqual(source_id(path), "0")
            self.assert_cover(embedded_cover(path), 1)
            stamp = path.stat().st_mtime_ns
            self.assertTrue(self.downloader().download(PLAYLIST_URL))
            self.assertEqual(path.stat().st_mtime_ns, stamp)
            lookup.assert_called_once()
            download.assert_not_called()

    def test_music_reuses_copied_track_after_retagging(self) -> None:
        """Match the library copy by source after its display tags change."""
        import shutil

        from mutagen.id3 import TALB

        self.playlist["entries"] = [make_track(0)]
        self.assertTrue(self.downloader().download(PLAYLIST_URL))
        path = next(self.root.rglob("*.mp3"))
        copy = self.root / "music-copy.mp3"
        shutil.copy2(path, copy)
        tags = ID3(copy)
        tags.add(TALB(encoding=3, text=["Playlist"]))
        tags.save(copy)

        def boundary(
            args: list[str], *, input: str, **kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            """Check that Music receives the existing ID and replacement artwork."""
            if "set rows" in input:
                return subprocess.CompletedProcess(args, 0, f"TRACKID\t{copy}\n", "")
            self.assertEqual(args[-5:-2], ["TRACKID", "Album 0", "Group 0"])
            self.assertEqual(Path(args[-2]).read_bytes(), embedded_cover(path))
            return subprocess.CompletedProcess(args, 0, "0 1 PLAYLISTID", "")

        with patch("yt_music_dl.core.apple_music.subprocess.run", side_effect=boundary):
            self.assertEqual(
                update_music_playlist("Playlist", [path], "PLAYLISTID"), (0, 1, "PLAYLISTID")
            )

    def test_playlist_order_tags_and_duplicate(self) -> None:
        """Check numbering, embedded metadata and repeated playlist entries."""
        existing = self.root / "existing.mp3"
        existing.write_bytes(b"unrelated")
        self.assertTrue(self.downloader().download(PLAYLIST_URL))
        self.assertFalse(self.opts["writethumbnail"])
        self.assertFalse(self.opts["noplaylist"])
        folder = self.root / "Night Drive 100%"
        self.assertEqual(
            set(self.root.iterdir()), {existing, folder, self.root / ".yt-music-playlists.json"}
        )
        self.assertEqual(existing.read_bytes(), b"unrelated")
        self.assertEqual(len(list(folder.iterdir())), 3)
        for position, i in enumerate([0, 1, 0], 1):
            path = folder / f"{position:02d} - Artist-{i}-Song-{i}.1-320kbps.mp3"
            tags = ID3(path)
            self.assertEqual(str(tags["TIT2"]), f"Song {i}.1")
            self.assertEqual(str(tags["TPE1"]), f"Artist {i}")
            self.assertEqual(str(tags["TPE2"]), f"Group {i}")
            self.assertEqual(str(tags["TALB"]), f"Album {i}")
            self.assertEqual(str(tags["TRCK"]), str(position))
            self.assertEqual(str(tags["TDRC"]), str(2020 + i))
            self.assertEqual(str(tags["TCON"]), "Jazz")
            self.assertEqual(tags["WOAS"].url, make_track(i)["webpage_url"])
            self.assert_cover(tags.getall("APIC")[0].data, i)

    def test_other_formats(self) -> None:
        """Verify tags and artwork across the remaining audio formats."""
        for ext in ["m4a", "opus", "flac"]:
            with self.subTest(ext=ext):
                self.playlist["entries"] = [make_track(1)]
                self.assertTrue(self.downloader(audio_format=ext).download(PLAYLIST_URL))
                (path,) = self.root.rglob(f"*.{ext}")
                if ext == "m4a":
                    tags = MP4(path)
                    self.assertEqual(tags["trkn"], [(1, 0)])
                    self.assertEqual(tags["©nam"], ["Song 1.1"])
                    cover = tags["covr"][0]
                else:
                    tags = FLAC(path) if ext == "flac" else OggOpus(path)
                    self.assertEqual(tags["tracknumber"], ["1"])
                    self.assertEqual(tags["title"], ["Song 1.1"])
                    if ext == "flac":
                        cover = tags.pictures[0].data
                    else:
                        cover = Picture(base64.b64decode(tags["metadata_block_picture"][0])).data
                self.assert_cover(cover, 1)
                self.assertEqual(source_id(path), "1")

    def test_multiple_qualities(self) -> None:
        """Check that each requested bitrate produces a separate tagged file."""
        self.playlist["entries"] = [make_track(0), make_track(1)]
        results = self.downloader().download_multi_quality(PLAYLIST_URL, ["192k", "128k"], "formal")
        self.assertEqual(len(results), 4)
        (folder,) = (p for p in self.root.iterdir() if p.is_dir())
        self.assertEqual(len(list(folder.iterdir())), 4)
        for result in results:
            path = result["path"]
            self.assertEqual(path.parent, folder)
            i = int(path.name[:2]) - 1
            self.assertEqual(
                path.name, f"0{i + 1} - Artist {i} - Song {i}.1 ({result['quality']}).mp3"
            )
            self.assert_cover(ID3(path).getall("APIC")[0].data, i)

    def test_single_with_no_artwork(self) -> None:
        """Keep a single track when no usable image exists."""
        self.playlist = make_track(0)
        self.playlist.pop("thumbnails")
        self.assertTrue(self.downloader().download(self.playlist["webpage_url"]))
        (path,) = self.root.iterdir()
        self.assertEqual(path.name, "Artist-0-Song-0.1-320kbps.mp3")
        self.assertEqual(ID3(path).getall("APIC"), [])

    @patch("yt_music_dl.core.downloader.update_music_playlist")
    def test_add_ninth_song_then_repeat(self, music: MagicMock) -> None:
        """Save only a newly appended song and skip it on the next run."""
        title = self.playlist["title"]
        music.return_value = (8, 8, "ABCDEF")
        self.playlist["entries"] = [make_track(i) for i in range(8)]
        self.assertTrue(self.downloader(apple_music=True).download(PLAYLIST_URL))
        original = {p: p.stat().st_mtime_ns for p in self.root.rglob("*.mp3")}
        self.assertEqual(len(original), 8)
        self.assertEqual(music.call_args.args[0], title)
        music.return_value = (1, 9, "ABCDEF")
        with patch.object(yt_dlp.YoutubeDL, "dl", side_effect=write_silence) as dl:
            self.playlist["entries"] = [make_track(i) for i in range(9)]
            self.assertTrue(self.downloader(apple_music=True).download(PLAYLIST_URL))
            self.assertEqual(dl.call_count, 1)
            (new_file,) = set(self.root.rglob("*.mp3")) - original.keys()
            self.assertEqual(source_id(new_file), "8")
            self.assertEqual([source_id(p) for p in music.call_args.args[1]], list("012345678"))
            self.assertEqual(len(list(self.root.rglob("*.mp3"))), 9)
            for path, modified in original.items():
                self.assertEqual(path.stat().st_mtime_ns, modified)

            # An unchanged or reordered playlist is a successful no-op for audio.
            music.return_value = (0, 9, "ABCDEF")
            self.playlist["entries"] = [make_track(i) for i in reversed(range(9))]
            self.assertTrue(self.downloader(apple_music=True).download(PLAYLIST_URL, "formal"))
            self.assertEqual(dl.call_count, 1)
            self.assertEqual([source_id(p) for p in music.call_args.args[1]], list("876543210"))

    @patch("yt_music_dl.core.downloader.update_music_playlist")
    def test_retry_music_without_redownloading(self, music: MagicMock) -> None:
        """Reuse completed audio when retrying a failed Music update."""
        music.side_effect = [RuntimeError("Permission denied"), (1, 1, "ABCDEF")]
        self.playlist["entries"] = [make_track(0)]
        self.assertFalse(self.downloader(apple_music=True).download(PLAYLIST_URL))
        with patch.object(yt_dlp.YoutubeDL, "dl") as dl:
            self.playlist["entries"] = [make_track(0)]
            self.assertTrue(self.downloader(apple_music=True).download(PLAYLIST_URL))
            self.assertEqual(music.call_count, 2)
            dl.assert_not_called()

    @patch("yt_music_dl.core.downloader.update_music_playlist")
    def test_renamed_playlist_keeps_folder_and_music_id(self, music: MagicMock) -> None:
        """Preserve the folder and library identity across a playlist rename."""
        music.side_effect = [(1, 1, "ABCDEF"), (1, 2, "ABCDEF"), (0, 2, "ABCDEF")]
        old_title = self.playlist["title"]
        self.playlist["entries"] = [make_track(0)]
        self.assertTrue(self.downloader(apple_music=True).download(PLAYLIST_URL))
        (first,) = self.root.rglob("*.mp3")
        self.playlist.update(title="New name", entries=[make_track(0), make_track(1)])
        with patch.object(yt_dlp.YoutubeDL, "dl", side_effect=write_silence) as dl:
            self.assertTrue(self.downloader(apple_music=True).download(PLAYLIST_URL + "&si=abc"))
            self.assertEqual(music.call_args.args[2:], ("ABCDEF", old_title))
            self.assertEqual(music.call_args.args[0], "New name")
            self.assertTrue(self.downloader(apple_music=True).download(PLAYLIST_URL))
            self.assertEqual(music.call_args.args[2:], ("ABCDEF", "New name"))
            self.assertEqual(dl.call_count, 1)
        self.assertTrue(first.is_file())
        self.assertEqual(len(list(first.parent.glob("*.mp3"))), 2)
        self.assertFalse((self.root / "New name").exists())

    @patch("yt_music_dl.core.downloader.update_music_playlist")
    def test_same_title_with_two_playlist_ids(self, music: MagicMock) -> None:
        """Keep unrelated playlists with identical titles separate."""
        music.side_effect = [(1, 1, "ABCDEF"), (1, 1, "123456"), (0, 1, "123456")]
        self.playlist["entries"] = [make_track(0)]
        self.assertTrue(self.downloader(apple_music=True).download(PLAYLIST_URL))
        self.playlist["id"] = "PLother"
        url = PLAYLIST_URL.replace("PLtest", "PLother")
        self.assertTrue(self.downloader(apple_music=True).download(url))
        self.assertEqual(music.call_args.args[2], "new")
        self.assertTrue(self.downloader(apple_music=True).download(url))
        self.assertEqual(music.call_args.args[2], "123456")
        self.assertEqual(len({p.parent for p in self.root.rglob("*.mp3")}), 2)

    def test_deleted_tracks_and_missing_bitrates_are_restored(self) -> None:
        """Recreate missing outputs without replacing existing ones."""
        self.playlist["entries"] = [make_track(1)]
        dl = self.downloader()
        first = dl.download_multi_quality(PLAYLIST_URL, ["320k", "192k"])
        self.assertEqual(len(first), 2)
        first[1]["path"].unlink()
        self.playlist["entries"] = [make_track(1)]
        second = dl.download_multi_quality(PLAYLIST_URL, ["320k", "192k"])
        self.assertEqual([r["path"] for r in second], [first[1]["path"]])
        self.playlist["entries"] = [make_track(1)]
        with patch.object(yt_dlp.YoutubeDL, "dl") as download:
            self.assertTrue(dl.download(PLAYLIST_URL, qualities=["320k", "192k"]))
            download.assert_not_called()

    def test_different_source_with_same_track_name(self) -> None:
        """Distinguish same-named tracks by source ID."""
        self.playlist["entries"] = [make_track(0)]
        self.assertTrue(self.downloader().download(PLAYLIST_URL))
        for _ in range(2):
            self.playlist["entries"] = [dict(make_track(1), track="Song 0.1", artists=["Artist 0"])]
            self.assertTrue(self.downloader().download(PLAYLIST_URL))
        self.assertCountEqual([source_id(f) for f in self.root.rglob("*.mp3")], ["0", "1"])

    def test_long_unicode_names_preserve_tags_and_suffix(self) -> None:
        """Shorten filenames while preserving Unicode tags and the bitrate suffix."""
        track = make_track(0)
        track["track"] = "أغنية " * 40
        self.playlist["title"] = "موسيقى " * 40
        self.playlist["entries"] = [track]
        self.assertTrue(self.downloader().download(PLAYLIST_URL))
        (folder,) = (p for p in self.root.iterdir() if p.is_dir())
        (path,) = folder.iterdir()
        self.assertLessEqual(len(folder.name.encode()), 255)
        self.assertLessEqual(len(path.name.encode()), 255)
        self.assertTrue(path.name.startswith("01 - Artist-0-"))
        self.assertTrue(path.name.endswith("-320kbps.mp3"))
        self.assertEqual(str(ID3(path)["TIT2"]), track["track"])

    def test_partial_playlist_keeps_positions(self) -> None:
        """Preserve numbering gaps for unavailable playlist entries."""
        self.playlist["entries"] = [make_track(0), None, make_track(1)]
        self.assertFalse(self.downloader().download(PLAYLIST_URL))
        (folder,) = (p for p in self.root.iterdir() if p.is_dir())
        self.assertEqual(sorted(p.name[:2] for p in folder.iterdir()), ["01", "03"])

    @patch("yt_music_dl.core.downloader.update_music_playlist", return_value=(1, 1, "ABCDEF"))
    def test_interactive_playlist_and_cover_fallback(self, music: MagicMock) -> None:
        """Exercise playlist prompts and recovery from invalid image data."""
        track = make_track(1)
        del track["album"]
        track["thumbnail"] = "https://example.invalid/broken"
        self.playlist["entries"] = [track]

        def get(url: str, **kwargs: object) -> Response:
            """Return invalid bytes for the broken URL and a fixture image otherwise."""
            if url.endswith("broken"):
                return response_with(b"not an image")
            return fetch_cover(url)

        with (
            patch("yt_music_dl.ui.interactive.print_banner"),
            patch("yt_music_dl.ui.interactive.fetch_track_preview", return_value=self.playlist),
            patch(
                "yt_music_dl.ui.interactive.Prompt.ask",
                side_effect=[PLAYLIST_URL, "1", "1", "1", "1"],
            ),
            patch("yt_music_dl.ui.interactive.Confirm.ask", return_value=False),
            patch("yt_music_dl.core.metadata.requests.get", side_effect=get),
        ):
            _interactive_loop(output_dir=str(self.root), apple_music=True)
        (folder,) = (p for p in self.root.iterdir() if p.is_dir())
        (path,) = folder.iterdir()
        music.assert_called_once_with(self.playlist["title"], [path], "", "", lyrics=False)
        tags = ID3(path)
        self.assertEqual(str(tags["TALB"]), "Song 1.1")
        self.assert_cover(tags.getall("APIC")[0].data, 1)

    def test_lyrics_backfill_and_preserve_tags(self) -> None:
        """Fill missing lyric tags without overwriting other metadata."""
        self.playlist["entries"] = [make_track(0)]
        record = {
            "trackName": "Song 0.1",
            "artistName": "Artist 0",
            "albumName": "Album 0",
            "duration": 0.1,
            "plainLyrics": "Fixture line ألف\nSecond test line",
        }
        for ext in ("mp3", "m4a", "flac", "opus"):
            with self.subTest(ext=ext):
                self.assertTrue(self.downloader(audio_format=ext).download(PLAYLIST_URL))
                (path,) = self.root.rglob(f"*.{ext}")
                self.assertEqual(embedded_lyrics(path), "")
                with (
                    patch.object(yt_dlp.YoutubeDL, "dl") as audio,
                    patch(
                        "requests.Session.get",
                        return_value=response_with(json.dumps([record]).encode()),
                    ) as get,
                ):
                    self.assertTrue(
                        self.downloader(audio_format=ext, lyrics=True).download(PLAYLIST_URL)
                    )
                    self.assertEqual(embedded_lyrics(path), record["plainLyrics"])
                    self.assertEqual(source_id(path), "0")
                    modified = path.stat().st_mtime_ns
                    self.assertEqual(fill_missing_lyrics([path]), 0)
                    self.assertEqual(modified, path.stat().st_mtime_ns)
                    get.assert_called_once()
                    audio.assert_not_called()
        (mp3,) = self.root.rglob("*.mp3")
        self.assert_cover(ID3(mp3).getall("APIC")[0].data, 0)

        def music_boundary(
            args: list[str], *, input: str, **kwargs: object
        ) -> subprocess.CompletedProcess[str]:
            """Verify Music reads lyrics from a private temporary file."""
            temporary_text = Path(args[-1])
            self.assertEqual(temporary_text.read_text(encoding="utf-8"), record["plainLyrics"])
            self.assertNotIn(record["plainLyrics"], input)
            self.assertIn("lyrics of trackRef", input)
            return subprocess.CompletedProcess(args, 0, "0 1 ABCDEF", "")

        with patch(
            "yt_music_dl.core.apple_music.subprocess.run", side_effect=music_boundary
        ) as run:
            self.assertEqual(update_music_playlist("Example", [mp3], lyrics=True), (0, 1, "ABCDEF"))
            self.assertFalse(Path(run.call_args.args[0][-1]).exists())

    def test_lyrics_lookup_failure_is_nonfatal(self) -> None:
        """Keep the local track usable after a lookup timeout."""
        self.playlist["entries"] = [make_track(1)]
        with patch("requests.Session.get", side_effect=Timeout()):
            self.assertTrue(self.downloader(lyrics=True).download(PLAYLIST_URL))
        (path,) = self.root.rglob("*.mp3")
        self.assertEqual(embedded_lyrics(path), "")
        self.assertEqual(source_id(path), "1")

    def test_lyrics_reject_uncertain_versions(self) -> None:
        """Reject conflicting lyric matches and incompatible versions."""
        signature = ("A", "B", "C", 200)
        record = {"trackName": "A", "artistName": "B", "duration": 200, "plainLyrics": "Example"}
        for change in ({"artistName": "D"}, {"duration": 210}, {"instrumental": True}):
            self.assertEqual(match_lyrics([{**record, **change}], *signature), "")
        self.assertEqual(match_lyrics([record, dict(record, plainLyrics="Other")], *signature), "")
        synced = dict(record, plainLyrics=None, syncedLyrics="[00:01.00] Plain line")
        self.assertEqual(match_lyrics([synced], *signature), "Plain line")

    def test_corrupt_index_keeps_files_safe(self) -> None:
        """Stop before fetching audio when the local playlist index is invalid."""
        index = self.root / ".yt-music-playlists.json"
        for invalid in ("{", "[]", '{"PLtest": {"folder": ".."}}'):
            index.write_text(invalid, encoding="utf-8")
            with patch.object(yt_dlp.YoutubeDL, "dl") as fetch:
                self.assertFalse(self.downloader().download(PLAYLIST_URL))
                fetch.assert_not_called()
                self.assertEqual(index.read_text(encoding="utf-8"), invalid)

    @patch("yt_music_dl.core.downloader.update_music_playlist")
    @patch("requests.Session.get")
    def test_integrations_disabled_during_simulation(
        self, get: MagicMock, music: MagicMock
    ) -> None:
        """Avoid lyrics and library updates during a dry run."""
        self.assertTrue(
            self.downloader(dry_run=True, lyrics=True, apple_music=True).download(PLAYLIST_URL)
        )
        music.assert_not_called()
        get.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_dry_run(self) -> None:
        """Inspect the playlist without writing audio files."""
        self.assertTrue(self.downloader(dry_run=True).download(PLAYLIST_URL))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_playlist_tab_uses_default_headers_in_preview_and_download(self) -> None:
        """Use default headers for playlist previews and extraction."""
        downloader = self.downloader()
        for url in (
            PLAYLIST_URL,
            "https://music.youtube.com/watch?list=PLtest",
            "https://music.youtube.com/browse/VLPLtest",
            "https://music.youtube.com/browse/MPREtest",
        ):
            with self.subTest(url=url):
                with patch("yt_music_dl.ui.interactive.yt_dlp.YoutubeDL") as ydl:
                    fetch_track_preview(url)
                    preview_options = ydl.call_args.args[0]
                for opts in (preview_options, downloader._build_ydl_opts(url=url)):
                    self.assertNotIn("http_headers", opts)
                    self.assertNotIn("extractor_args", opts)
                    self.assertFalse(opts["noplaylist"])
        batch = self.downloader(batch=True)._build_ydl_opts()
        self.assertNotIn("http_headers", batch)
        self.assertNotIn("extractor_args", batch)
        single = downloader._build_ydl_opts(url="https://music.youtube.com/watch?v=test")
        self.assertIn("Android", single["http_headers"]["User-Agent"])
        browser = self.downloader(browser="firefox")._build_ydl_opts(url=PLAYLIST_URL)
        self.assertEqual(browser["cookiesfrombrowser"], ("firefox",))

    def test_cli_only_forces_player_clients_when_requested(self) -> None:
        """Pass explicit player clients through the CLI only when supplied."""
        for flags, expected in [([], None), (["--client", "android,ios"], ["android", "ios"])]:
            with (
                self.subTest(flags=flags),
                patch("sys.argv", ["yt-music-dl", PLAYLIST_URL, *flags]),
                patch("yt_music_dl.cli.check_dependencies", return_value=True),
                patch("yt_music_dl.cli.YtMusicDownloader") as constructor,
                self.assertRaises(SystemExit) as exit_status,
            ):
                main()
            self.assertEqual(exit_status.exception.code, 0)
            clients = constructor.call_args.kwargs["player_clients"]
            self.assertEqual(clients, expected)
            opts = self.downloader(player_clients=clients)._build_ydl_opts(url=PLAYLIST_URL)
            self.assertEqual(
                opts.get("extractor_args", {}).get("youtube", {}).get("player_client"), expected
            )

    def test_watch_url_only_expands_with_batch(self) -> None:
        """Keep shared song links single unless batch mode is enabled."""
        url = "https://music.youtube.com/watch?v=test&list=PLtest"
        for batch in (False, True):
            with patch("yt_music_dl.ui.interactive.yt_dlp.YoutubeDL") as ydl:
                fetch_track_preview(url, batch=batch)
                self.assertEqual(ydl.call_args.args[0]["noplaylist"], not batch)
            options = self.downloader(batch=batch)._build_ydl_opts(url=url)
            self.assertEqual(options["noplaylist"], not batch)

    def test_playlist_links(self) -> None:
        """Distinguish playlist pages from links to individual songs."""
        self.assertTrue(is_playlist_url(PLAYLIST_URL))
        self.assertFalse(is_playlist_url("https://music.youtube.com/watch?v=test&list=PLtest"))
        self.assertFalse(is_playlist_url("https://music.youtube.com/watch?v=test"))
        self.assertFalse(is_playlist_url("https://music.youtube.com/watch?v=test&list=RDtest"))
