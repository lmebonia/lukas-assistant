import re
import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    daily_draft_cap: int
    quiet_seconds: int
    triage_model: str
    draft_model: str
    draft_timeout_seconds: int
    repo_path: Path
    luka_id: str
    bot_user_id: str
    bot_dm: str
    team_id: str
    workspace_host: str
    tz: str
    db_path: Path
    rules_path: Path


INT_KEYS = {"daily_draft_cap", "quiet_seconds", "draft_timeout_seconds"}
EDITABLE_KEYS = INT_KEYS | {"triage_model", "draft_model"}


def _path(value: str, base: Path) -> Path:
    p = Path(value).expanduser()
    return p if p.is_absolute() else (base / p).resolve()


def load_config(path: Path) -> Config:
    path = Path(path)
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    base = path.parent
    return Config(
        daily_draft_cap=int(raw["daily_draft_cap"]),
        quiet_seconds=int(raw["quiet_seconds"]),
        triage_model=raw["triage_model"],
        draft_model=raw["draft_model"],
        draft_timeout_seconds=int(raw["draft_timeout_seconds"]),
        repo_path=_path(raw["repo_path"], base),
        luka_id=raw["luka_id"],
        bot_user_id=raw["bot_user_id"],
        bot_dm=raw["bot_dm"],
        team_id=raw["team_id"],
        workspace_host=raw["workspace_host"],
        tz=raw["tz"],
        db_path=_path(raw["db_path"], base),
        rules_path=_path(raw["rules_path"], base),
    )


def save_setting(path: Path, key: str, value: int | str) -> None:
    path = Path(path)
    rendered = str(value) if isinstance(value, int) else f'"{value}"'
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(rf"^{re.escape(key)}\s*=.*$", re.MULTILINE)
    if not pattern.search(text):
        raise KeyError(key)
    path.write_text(pattern.sub(f"{key} = {rendered}", text, count=1), encoding="utf-8")
