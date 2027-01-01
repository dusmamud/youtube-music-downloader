"""Regression coverage for the interactive bitrate menu."""

import unittest

from yt_music_dl.ui.interactive import _parse_quality


class TestQualitySelection(unittest.TestCase):
    """Keep menu choices and multi-file output ordering stable across formats."""

    def test_single_choices(self) -> None:
        """Distinguish option four from the shortcut for every quality."""
        for audio_format, first, fourth in (
            ("mp3", "320", "128"),
            ("m4a", "256", "48"),
            ("opus", "141", "96"),
        ):
            with self.subTest(audio_format=audio_format):
                self.assertEqual(_parse_quality(audio_format, "1"), (first, []))
                self.assertEqual(_parse_quality(audio_format, "4"), (fourth, []))

    def test_all_qualities(self) -> None:
        """Export the highest bitrate first even when Opus lists its native rate first."""
        for audio_format, rates in (
            ("mp3", ["320k", "256k", "192k", "128k"]),
            ("m4a", ["256k", "192k", "128k", "48k"]),
            ("opus", ["160k", "141k", "128k", "96k"]),
        ):
            for choice in ("5", "all", "1,2,3,4", "1 2 3 4"):
                with self.subTest(audio_format=audio_format, choice=choice):
                    self.assertEqual(_parse_quality(audio_format, choice), ("best", rates))

    def test_custom_rates_and_duplicates(self) -> None:
        """Preserve selection order and accept custom list entries only for MP3."""
        self.assertEqual(_parse_quality("mp3", "2, 96k, 2"), ("best", ["256k", "96k"]))
        self.assertEqual(_parse_quality("m4a", "2, 96k"), ("192", []))
        self.assertEqual(_parse_quality("opus", "3 1 3"), ("best", ["128k", "141k"]))

    def test_invalid_input(self) -> None:
        """Use the original format-specific fallback for an unknown menu option."""
        for audio_format, default in (("mp3", "320"), ("m4a", "256"), ("opus", "best")):
            with self.subTest(audio_format=audio_format):
                self.assertEqual(_parse_quality(audio_format, "unknown"), (default, []))
