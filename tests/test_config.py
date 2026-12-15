import shutil
from pathlib import Path

from assistant.config import load_config, save_setting

ROOT = Path(__file__).resolve().parent.parent


def test_load_defaults():
    cfg = load_config(ROOT / "config.toml")
    assert cfg.daily_draft_cap == 15
    assert cfg.quiet_seconds == 90
    assert cfg.triage_model == "haiku"
    assert cfg.draft_model == "opus"
    assert cfg.draft_timeout_seconds == 300
    assert cfg.repo_path.is_absolute()
    assert cfg.repo_path.name == "public-transport-systems"


def test_save_setting_roundtrip(tmp_path):
    p = tmp_path / "config.toml"
    shutil.copy(ROOT / "config.toml", p)
    save_setting(p, "daily_draft_cap", 20)
    cfg = load_config(p)
    assert cfg.daily_draft_cap == 20
    assert cfg.quiet_seconds == 90
    assert cfg.draft_model == "opus"
