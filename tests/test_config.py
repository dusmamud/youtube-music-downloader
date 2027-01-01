import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

if str(Path(__file__).resolve().parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from yt_music_dl import config
from yt_music_dl.cli import create_parser


class TestConfigPathDetection(unittest.TestCase):
    """Verify directory selection and command-line overrides."""

    def setUp(self) -> None:
        """Save the active download directory for restoration."""
        self.original_output_dir = config.OUTPUT_DIR

    def tearDown(self) -> None:
        """Restore the previous output directory."""
        config.OUTPUT_DIR = self.original_output_dir

    def test_set_output_dir(self) -> None:
        """Test dynamic set_output_dir method."""
        test_path = "/custom/download/path"
        config.set_output_dir(test_path)
        self.assertIn("custom", config.OUTPUT_DIR)

    @patch("os.getenv")
    def test_termux_detection_env(self, mock_getenv: MagicMock) -> None:
        """Test detection when TERMUX_VERSION environment variable is present."""
        mock_getenv.side_effect = lambda k, default=None: (
            "0.118.0" if k == "TERMUX_VERSION" else default
        )
        self.assertTrue(config.is_termux_environment())

    def test_cli_output_flag_overrides_config(self) -> None:
        """Test that passing -o in CLI updates output directory and parser."""
        parser = create_parser()
        args = parser.parse_args(["-o", "/tmp/my_music"])
        self.assertEqual(args.output, "/tmp/my_music")

    @patch("yt_music_dl.config.Path.cwd")
    def test_cwd_downloads_creation(self, mock_cwd: MagicMock) -> None:
        """Test that running from a custom working directory creates a downloads subfolder."""
        mock_cwd.return_value = Path("/workspace/my_project")
        resolved = config.get_default_download_dir()
        self.assertEqual(resolved.name, "downloads")
        self.assertEqual(resolved.parent.name, "my_project")

    @patch("yt_music_dl.config.Path.cwd")
    def test_cwd_already_download_dir(self, mock_cwd: MagicMock) -> None:
        """Use the current downloads directory without nesting another one."""
        target = Path("/workspace/my_project/downloads").resolve()
        mock_cwd.return_value = target
        resolved = config.get_default_download_dir()
        self.assertEqual(resolved.name, "downloads")
        self.assertEqual(resolved, target)
