"""Golden tests for the YAML -> Karabiner conversion.

Each tests/golden/<case>.yaml is a keyboard file and <case>.json is the
Karabiner rule the merge makes from it. After changing what the merge
produces on purpose, run `task golden` to rewrite the .json files, then
check `git diff tests/golden`.
"""
import json
import os
import shutil
from pathlib import Path

import pytest

from src.config import config
from src.logic import merge_kb_config
from src.logic.notices import notices
from src.logic.yaml_config import YAML_Config

GOLDEN_DIR = Path(__file__).parent / 'golden'
CASES = sorted(path.stem for path in GOLDEN_DIR.glob('*.yaml'))


def _rule(case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """The rule the merge makes from a golden keyboard, read the way the app
    reads a keyboard file."""
    monkeypatch.setattr(config, 'enabled_flag', True)
    keyboard = tmp_path / f'{case}.yaml'
    shutil.copy(GOLDEN_DIR / f'{case}.yaml', keyboard)  # load() may move or rewrite it
    YAML_Config().load(str(keyboard))
    problem = notices.current()
    assert problem is None, f"{case}.yaml didn't load cleanly: {problem}"
    return merge_kb_config.yaml_to_karabiner(YAML_Config().data)


def _as_text(rule: dict) -> str:
    return json.dumps(rule, indent=4, ensure_ascii=False) + '\n'


def test_there_are_golden_cases():
    assert CASES


@pytest.mark.parametrize('case', CASES)
def test_rule_matches_golden(case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                             request: pytest.FixtureRequest):
    actual = _as_text(_rule(case, tmp_path, monkeypatch))
    expected_path = GOLDEN_DIR / f'{case}.json'
    if request.config.getoption('update_golden'):
        expected_path.write_text(actual, encoding='utf-8')
        return
    assert expected_path.exists(), f"No {expected_path.name}: run task golden"
    assert actual == expected_path.read_text(encoding='utf-8'), (
        "The rule changed. If that's intended, run task golden and check git diff tests/golden.")


def test_every_expected_rule_has_a_keyboard():
    orphans = sorted(path.name for path in GOLDEN_DIR.glob('*.json') if path.stem not in CASES)
    assert not orphans, f"Delete these or add their .yaml: {orphans}"


def test_golden_rules_pass_karabiner_lint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    if not os.path.isfile(merge_kb_config.KARABINER_CLI):
        pytest.skip("Karabiner-Elements is not installed")
    rules = [{**_rule(case, tmp_path, monkeypatch), 'description': case} for case in CASES]
    assert merge_kb_config.lint_rules(rules) is None
