import json
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

# Ensure project root is in sys.path
if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from yt_music_dl.utils.updater import check_for_updates, display_update_notification, parse_version


class TestUpdater(unittest.TestCase):
    """Check version comparisons and update notifications without contacting PyPI."""

    def test_parse_version(self) -> None:
        """Compare dotted versions numerically with or without a leading v."""
        self.assertEqual(parse_version("1.1.5"), (1, 1, 5))
        self.assertEqual(parse_version("v1.2.0"), (1, 2, 0))
        self.assertTrue(parse_version("1.1.6") > parse_version("1.1.5"))
        self.assertTrue(parse_version("2.0.0") > parse_version("1.9.9"))
        self.assertFalse(parse_version("1.1.5") > parse_version("1.1.5"))
        self.assertFalse(parse_version("1.1.4") > parse_version("1.1.5"))

    @patch("urllib.request.urlopen")
    @patch("yt_music_dl.utils.updater.__version__", "1.1.5")
    def test_check_for_updates_available(self, mock_urlopen: MagicMock) -> None:
        """Return the newer version published by the package index."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({"info": {"version": "1.2.0"}}).encode("utf-8")
        mock_response.__enter__.return_value = mock_response
        mock_urlopen.return_value = mock_response

        latest = check_for_updates()
        self.assertEqual(latest, "1.2.0")

    @patch("urllib.request.urlopen")
    @patch("yt_music_dl.utils.updater.__version__", "1.1.5")
    def test_check_for_updates_not_available(self, mock_urlopen: MagicMock) -> None:
        """Suppress notifications when the installed version is current."""
        mock_response = MagicMock()
        mock_response.status = 200
        mock_response.read.return_value = json.dumps({"info": {"version": "1.1.5"}}).encode("utf-8")
        mock_response.__enter__.return_value = mock_response
        mock_urlopen.return_value = mock_response

        latest = check_for_updates()
        self.assertIsNone(latest)

    @patch("urllib.request.urlopen")
    def test_check_for_updates_network_error(self, mock_urlopen: MagicMock) -> None:
        """Treat an unreachable package index as no update."""
        mock_urlopen.side_effect = Exception("Connection timed out")
        latest = check_for_updates()
        self.assertIsNone(latest)

    @patch("yt_music_dl.utils.updater.console.print")
    def test_display_update_notification(self, mock_print: MagicMock) -> None:
        # Should execute cleanly without throwing
        """Render the update notice and accept a missing version."""
        display_update_notification("1.2.0")
        self.assertTrue(mock_print.called)
        display_update_notification(None)
