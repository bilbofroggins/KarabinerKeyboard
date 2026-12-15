"""Usage statistics: when they are sent, and the settings that stop them."""
import json
import os
import re
import sys
from pathlib import Path

import pytest
import yaml

from src import analytics
from src.logic.notices import notices
from src.logic.settings import UNREADABLE, settings


@pytest.fixture
def built_app(monkeypatch):
    """Pretend to be the PyInstaller app, and record what would be sent."""
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    sent: list[dict] = []
    monkeypatch.setattr(analytics, '_post', lambda url, body: sent.append(json.loads(body)))
    return sent


def settings_file() -> dict:
    with open(settings.path(), encoding='utf-8') as file:
        return yaml.safe_load(file)


def test_never_sent_from_source(monkeypatch):
    monkeypatch.delattr(sys, 'frozen', raising=False)
    assert analytics.off_reason() == "running from source"
    assert not analytics.can_change()
    analytics._send_telemetry('app_launch')  # conftest fails the test if it posts


def test_built_app_sends_by_default(built_app):
    assert analytics.enabled()
    analytics._send_telemetry('app_launch')
    [event] = built_app
    assert event['event'] == 'app_launch'
    assert set(event) == {'anonymous_id', 'event', 'architecture', 'macos_version',
                          'app_version'}
    with open(analytics.id_path(), encoding='utf-8') as file:
        assert file.read() == event['anonymous_id']
    analytics._send_telemetry('update_started')
    assert built_app[1]['anonymous_id'] == event['anonymous_id']


def worker_patterns() -> dict[str, re.Pattern]:
    """The field patterns the Worker accepts, from telemetry/src/event.js."""
    source = (Path(__file__).parent.parent / 'telemetry/src/event.js').read_text()
    block = source[source.index('const PATTERNS = {'):source.index('};')]
    # These regex literals use only syntax Python's re reads the same way
    return {name: re.compile(pattern)
            for name, pattern in re.findall(r'^\s+(\w+): /(.+)/,$', block, re.M)}


@pytest.mark.parametrize('event', ['app_launch', 'update_started', 'update_completed'])
def test_the_worker_accepts_what_is_sent(built_app, event):
    patterns = worker_patterns()
    assert len(patterns) == 5
    analytics._send_telemetry(event)
    [sent] = built_app
    assert set(sent) == set(patterns)
    for name, value in sent.items():
        assert isinstance(value, str) and patterns[name].fullmatch(value), name


@pytest.mark.parametrize('value', ['1', 'true', 'yes'])
def test_do_not_track(built_app, monkeypatch, value):
    monkeypatch.setenv('DO_NOT_TRACK', value)
    assert analytics.off_reason() == "DO_NOT_TRACK is set"
    assert not analytics.can_change()
    analytics._send_telemetry('app_launch')
    assert built_app == []


def test_do_not_track_0_is_not_set(built_app, monkeypatch):
    monkeypatch.setenv('DO_NOT_TRACK', '0')
    assert analytics.enabled()


def test_turning_off_saves_it_deletes_the_id_and_stops_sending(built_app):
    analytics._send_telemetry('app_launch')
    old_id = built_app[0]['anonymous_id']
    assert analytics.set_enabled(False)
    assert settings_file() == {'telemetry': False, 'telemetry_notice_seen': True}
    assert not os.path.exists(analytics.id_path())
    assert analytics.off_reason() == "turned off" and analytics.can_change()
    analytics.track_event('app_launch')
    analytics._send_telemetry('app_launch')
    assert len(built_app) == 1

    settings._data = None  # as on the next launch
    assert analytics.off_reason() == "turned off"

    assert analytics.set_enabled(True)
    analytics._send_telemetry('app_launch')
    assert built_app[1]['anonymous_id'] != old_id


def test_track_event_starts_no_thread_when_off(monkeypatch):
    started = []
    monkeypatch.setattr(analytics.threading, 'Thread',
                        lambda *a, **k: started.append(k))
    analytics.track_event('app_launch')  # from source: off
    assert started == []


def test_banner_shows_until_closed(built_app):
    assert analytics.notice_due()
    analytics.notice_seen()
    assert not analytics.notice_due()
    assert settings_file() == {'telemetry_notice_seen': True}
    assert analytics.enabled()


def test_banner_not_shown_when_nothing_is_sent(built_app, monkeypatch):
    monkeypatch.setenv('DO_NOT_TRACK', '1')
    assert not analytics.notice_due()


def test_unknown_settings_are_kept(built_app):
    os.makedirs(os.path.dirname(settings.path()))
    with open(settings.path(), 'w', encoding='utf-8') as file:
        file.write("future_setting: 3\n")
    analytics.set_enabled(False)
    assert settings_file() == {'future_setting': 3, 'telemetry': False,
                               'telemetry_notice_seen': True}


@pytest.mark.parametrize('text', ['telemetry: [', '- a list', 'telemetry: "off"'])
def test_unreadable_or_odd_settings_mean_off(built_app, text):
    os.makedirs(os.path.dirname(settings.path()))
    with open(settings.path(), 'w', encoding='utf-8') as file:
        file.write(text)
    assert not analytics.enabled()
    assert not analytics.notice_due()
    analytics._send_telemetry('app_launch')
    assert built_app == []


def test_unreadable_settings_are_reported_and_moved_aside_on_save(built_app):
    folder = os.path.dirname(settings.path())
    os.makedirs(folder)
    with open(settings.path(), 'w', encoding='utf-8') as file:
        file.write('telemetry: [')
    assert analytics.off_reason() == "settings.yaml can't be read"
    assert analytics.can_change()
    shown = notices.current()
    assert shown is not None and shown.title == UNREADABLE

    assert analytics.set_enabled(True)
    assert settings_file() == {'telemetry': True, 'telemetry_notice_seen': True}
    with open(os.path.join(folder, 'settings.yaml.broken'), encoding='utf-8') as file:
        assert file.read() == 'telemetry: ['
    assert notices.current() is None
    assert analytics.enabled()


def test_a_failed_save_is_shown_and_changes_nothing(built_app, monkeypatch):
    def full_disk(path, data):
        raise OSError(28, 'No space left on device', path)
    monkeypatch.setattr('src.logic.settings.write_yaml', full_disk)
    analytics._send_telemetry('app_launch')
    assert not analytics.set_enabled(False)
    shown = notices.current()
    assert shown is not None and shown.title == "Couldn't save your settings"
    assert analytics.enabled()
    assert os.path.exists(analytics.id_path())


def test_preview_from_source_logs_instead_of_sending(monkeypatch, caplog):
    """`task run:stats`: the banner and Help switch work as in the built app,
    and conftest fails the test if anything is posted."""
    monkeypatch.delattr(sys, 'frozen', raising=False)
    monkeypatch.setenv(analytics.PREVIEW_ENV, '1')
    assert analytics.off_reason() is None
    assert analytics.notice_due()
    with caplog.at_level('INFO', logger=analytics.__name__):
        analytics._send_telemetry('app_launch')
    assert '"event": "app_launch"' in caplog.text
    analytics.turn_off()
    assert analytics.off_reason() == "turned off"


@pytest.mark.parametrize('value', ['', '0'])
def test_preview_needs_a_value(monkeypatch, value):
    monkeypatch.delattr(sys, 'frozen', raising=False)
    monkeypatch.setenv(analytics.PREVIEW_ENV, value)
    assert analytics.off_reason() == "running from source"
