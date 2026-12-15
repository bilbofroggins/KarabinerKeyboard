"""Anonymous usage statistics.

Each launch and each update sends one small message to config.telemetry_url,
a Cloudflare Worker (telemetry/): the event ('app_launch', 'update_started' or
'update_completed'), a random ID kept in ~/.config/karabiner_keyboard/.analytics_id,
the CPU architecture, the macOS version and the app version. Nothing about
keyboards, keys or files. Cloudflare sees the IP address the request comes
from, as with any web request; the Worker doesn't read or store it, and it
deletes events after 13 months.

The Worker rejects anything but exactly these five fields in the expected
formats (telemetry/src/event.js), so a change here needs one there, deployed
first, and releases already out keep sending the old payload.

Nothing is sent when:
- the app runs from source rather than as the built app,
- DO_NOT_TRACK is set to anything but 0,
- the user turned it off in Help or in the first-launch banner
  (`telemetry: false` in settings.yaml), or settings.yaml can't be read.
Turning it off deletes the random ID, so turning it on again starts a new one.

To try the banner and the Help switch from source, run `task run:stats`. It
sets KARABINER_KEYBOARD_STATS_PREVIEW=1: everything behaves as in the built
app, with the real settings.yaml, except that each event is written to
app.log instead of being sent.

Sending happens on a background thread and never shows an error.
"""
import hashlib
import json
import logging
import os
import platform
import sys
import threading
import uuid

import requests

from src.config import config
from src.logic.safe_write import write_text
from src.logic.settings import settings
from src.versions.version import __version__

logger = logging.getLogger(__name__)

WHAT_IS_SENT = ("each launch and update sends a random ID, your Mac's chip, "
                "macOS version and app version to the developer. Nothing about "
                "your keyboards.")


def what_is_sent(on: bool) -> str:
    return f"E{WHAT_IS_SENT[1:]}" if on else f"When on, {WHAT_IS_SENT}"


PREVIEW_ENV = 'KARABINER_KEYBOARD_STATS_PREVIEW'


def preview() -> bool:
    """Running from source with `task run:stats` (see the top of this file)."""
    return os.environ.get(PREVIEW_ENV, '') not in ('', '0')


def id_path() -> str:
    return os.path.join(config.app_config_dir, '.analytics_id')


def off_reason() -> str | None:
    """Why nothing is sent, or None when statistics are on."""
    if not getattr(sys, 'frozen', False) and not preview():
        return "running from source"
    if os.environ.get('DO_NOT_TRACK', '') not in ('', '0'):
        return "DO_NOT_TRACK is set"
    if settings.unreadable:
        return "settings.yaml can't be read"
    if settings.get('telemetry', True) is not True:
        return "turned off"
    return None


def enabled() -> bool:
    return off_reason() is None


def can_change() -> bool:
    """Whether the setting decides (it doesn't when running from source or
    when DO_NOT_TRACK is set)."""
    return off_reason() in (None, "turned off", "settings.yaml can't be read")


def set_enabled(on: bool) -> bool:
    """Save the user's choice. Turning it off deletes the random ID. Either
    way the first-launch banner counts as seen. False if it couldn't be saved."""
    if not settings.update(telemetry=on, telemetry_notice_seen=True):
        return False
    if not on:
        try:
            os.remove(id_path())
        except FileNotFoundError:
            pass
        except OSError as e:
            logger.warning("Couldn't delete %s: %s", id_path(), e)
    logger.info("Usage statistics turned %s", "on" if on else "off")
    return True


def turn_off() -> None:
    set_enabled(False)


def turn_on() -> None:
    set_enabled(True)


def notice_due() -> bool:
    """Show the one-time banner: statistics are on and it hasn't been closed."""
    return enabled() and settings.get('telemetry_notice_seen') is not True


def notice_seen() -> None:
    settings.update(telemetry_notice_seen=True)


def get_anonymous_id() -> str:
    """The persistent random ID, created the first time."""
    path = id_path()
    try:
        with open(path, encoding='utf-8') as file:
            anon_id = file.read().strip()
        if anon_id:
            return anon_id
    except FileNotFoundError:
        pass
    except (OSError, UnicodeDecodeError):
        return "unknown"
    # A hash of a random UUID: not derived from the Mac or the user.
    anon_id = hashlib.sha256(str(uuid.uuid4()).encode()).hexdigest()[:16]
    try:
        write_text(path, anon_id)
    except OSError:
        return "unknown"
    return anon_id


def get_system_info() -> dict:
    return {
        "architecture": platform.machine(),
        "macos_version": platform.mac_ver()[0],
        "app_version": __version__,
    }


def _post(url: str, body: str) -> None:
    requests.post(url, data=body, timeout=5,
                  headers={'Content-Type': 'application/json'})


def _send_telemetry(event_name: str) -> None:
    """Send one event (runs on a background thread)."""
    try:
        if not enabled():
            return
        data = {
            "anonymous_id": get_anonymous_id(),
            "event": event_name,
            **get_system_info(),
        }
        if preview():
            logger.info("Statistics preview, not sent: %s", json.dumps(data))
            return
        if config.telemetry_url:
            _post(config.telemetry_url, json.dumps(data))
    except Exception:
        logger.debug("Couldn't send %s", event_name, exc_info=True)


def track_event(event_name: str) -> None:
    """Send an event in the background, if statistics are on."""
    if not enabled():
        return
    threading.Thread(target=_send_telemetry, args=(event_name,), daemon=True).start()
