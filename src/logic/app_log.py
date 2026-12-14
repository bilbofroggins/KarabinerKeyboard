"""The app's log file, app.log in the config folder."""
import logging
import logging.handlers
import os
import subprocess
import sys

from src.config import config

MAX_LOG_BYTES = 1_000_000
LOG_BACKUPS = 3  # app.log.1 to app.log.3

logger = logging.getLogger(__name__)


def log_path() -> str:
    return os.path.join(config.app_config_dir, 'app.log')


def setup_logging() -> None:
    """Log to app.log, rotated at MAX_LOG_BYTES, and to stdout.

    If app.log can't be opened the app still starts, logging to stdout only.
    """
    path = log_path()
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    problem = None
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(
            path, maxBytes=MAX_LOG_BYTES, backupCount=LOG_BACKUPS, encoding='utf-8'))
    except OSError as e:
        problem = e
    logging.basicConfig(level=logging.DEBUG,
                        format='%(asctime)s - %(levelname)s - %(message)s',
                        handlers=handlers)
    if problem is not None:
        logger.error("Logging to stdout only: could not open %s: %s", path, problem)


def open_log() -> None:
    """Show app.log in the default text editor."""
    path = log_path()
    try:
        subprocess.Popen(['open', '-t', path], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as e:
        logger.error("Could not open %s: %s", path, e)
