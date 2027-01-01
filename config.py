"""
Backward compatibility bridge for config imports.
Redirects to yt_music_dl.config.
"""

from yt_music_dl.config import ANDROID_DEVICE_PROFILES as ANDROID_DEVICE_PROFILES
from yt_music_dl.config import BACKOFF_FACTOR as BACKOFF_FACTOR
from yt_music_dl.config import DEFAULT_AUTH_MODE as DEFAULT_AUTH_MODE
from yt_music_dl.config import DEFAULT_BROWSER as DEFAULT_BROWSER
from yt_music_dl.config import DEFAULT_DOWNLOAD_DIR as DEFAULT_DOWNLOAD_DIR
from yt_music_dl.config import DEFAULT_FORMAT as DEFAULT_FORMAT
from yt_music_dl.config import DEFAULT_PLAYER_CLIENTS as DEFAULT_PLAYER_CLIENTS
from yt_music_dl.config import DEFAULT_QUALITY as DEFAULT_QUALITY
from yt_music_dl.config import FALLBACK_PLAYER_CLIENTS as FALLBACK_PLAYER_CLIENTS
from yt_music_dl.config import JS_ENGINE as JS_ENGINE
from yt_music_dl.config import LOCAL_FEATURES as LOCAL_FEATURES
from yt_music_dl.config import MAX_RETRIES as MAX_RETRIES
from yt_music_dl.config import OUTPUT_DIR as OUTPUT_DIR
from yt_music_dl.config import PACKAGE_DIR as PACKAGE_DIR
from yt_music_dl.config import PROJECT_ROOT as PROJECT_ROOT
from yt_music_dl.config import QUALITY_PRESETS as QUALITY_PRESETS
from yt_music_dl.config import RETRY_DELAY as RETRY_DELAY
from yt_music_dl.config import SOCKET_TIMEOUT as SOCKET_TIMEOUT
from yt_music_dl.config import SUPPORTED_BROWSERS as SUPPORTED_BROWSERS
from yt_music_dl.config import SUPPORTED_FORMATS as SUPPORTED_FORMATS
from yt_music_dl.config import Path as Path
from yt_music_dl.config import get_default_download_dir as get_default_download_dir
from yt_music_dl.config import is_termux_environment as is_termux_environment
from yt_music_dl.config import os as os
from yt_music_dl.config import set_output_dir as set_output_dir
