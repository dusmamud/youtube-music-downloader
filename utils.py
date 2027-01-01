"""
Backward compatibility bridge for utils imports.
Redirects to yt_music_dl.utils.
"""

from yt_music_dl.core.device_profiler import get_random_android_device
from yt_music_dl.utils import (
    check_dependencies,
    cleanup_test_files,
    console,
    detect_available_browsers,
    format_filename,
    handle_cookie_error_suggestion,
    log_error,
    log_info,
    log_success,
    log_warning,
    sanitize_name,
)

__all__ = [
    "console",
    "log_info",
    "log_success",
    "log_warning",
    "log_error",
    "check_dependencies",
    "detect_available_browsers",
    "handle_cookie_error_suggestion",
    "sanitize_name",
    "format_filename",
    "cleanup_test_files",
    "get_random_android_device",
]
