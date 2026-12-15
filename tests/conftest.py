import pytest

from src import analytics
from src.config import config
from src.logic import keyboards, merge_kb_config
from src.logic.notices import notices
from src.logic.settings import settings
from src.logic.yaml_config import YAML_Config


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption('--update-golden', action='store_true',
                     help='rewrite tests/golden/*.json from what the merge makes now')


@pytest.fixture(autouse=True)
def isolate_real_config(tmp_path_factory, monkeypatch):
    """Keep every test away from the real ~/.config files.

    The app computes these paths at import time, so changing HOME is not enough.
    """
    sandbox = tmp_path_factory.mktemp('config')
    monkeypatch.setattr(config, 'app_config_dir', str(sandbox / 'karabiner_keyboard'))
    monkeypatch.setattr(config, 'layouts_dir', str(sandbox / 'karabiner_keyboard' / 'layouts'))
    karabiner_json = str(sandbox / 'karabiner' / 'karabiner.json')
    monkeypatch.setattr(config, 'kb_config_location', karabiner_json)
    monkeypatch.setattr(merge_kb_config, 'KARABINER_CONFIG_PATH', karabiner_json)
    monkeypatch.setattr(keyboards, '_manager', None)
    monkeypatch.setattr(YAML_Config, '_instance', None)  # the open keyboard
    monkeypatch.setattr(settings, '_data', None)  # read settings.yaml afresh
    monkeypatch.setattr(settings, '_unreadable', False)
    monkeypatch.delenv('DO_NOT_TRACK', raising=False)
    monkeypatch.delenv(analytics.PREVIEW_ENV, raising=False)  # task run:stats

    def no_sending(url: str, body: str) -> None:  # BaseException: not swallowed
        pytest.fail(f"a test tried to send usage statistics: {body}")
    monkeypatch.setattr(analytics, '_post', no_sending)
    notices.dismiss()  # a banner left by an earlier test
