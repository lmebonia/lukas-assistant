import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

from assistant import prompts
from assistant.config import Config
from assistant.models import Draft, Msg, TriageResult

RO = Path(__file__).resolve().parent / "ro.py"
RO_COMMAND = f"{sys.executable} {RO}"
ALLOWED_TOOLS = f"Bash({RO_COMMAND}:*)"

TRIAGE_SCHEMA = {
    "type": "object",
    "properties": {"relevant": {"type": "boolean"}, "reason": {"type": "string"},
                   "trigger_ts": {"type": ["string", "null"]}},
    "required": ["relevant", "reason", "trigger_ts"],
}
DRAFT_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"}, "confidence": {"enum": ["checked", "unsure"]},
                   "sources": {"type": "array", "items": {"type": "string"}}},
    "required": ["text", "confidence", "sources"],
}
COMMAND_SCHEMA = {
    "type": "object",
    "properties": {"intent": {"enum": ["look", "add_rule", "list_rules", "delete_rule", "set_setting", "other"]},
                   "rule": {"type": "string"}, "index": {"type": "integer"},
                   "key": {"type": "string"}, "value": {"type": "string"}},
    "required": ["intent", "rule", "index", "key", "value"],
}


class DraftFailed(Exception):
    pass


class ClaudeRunner:
    def __init__(self, cfg: Config, run: Callable = subprocess.run):
        self._cfg = cfg
        self._run = run
        self._neutral_cwd = tempfile.gettempdir()

    def _claude(self, argv: list[str], prompt: str, cwd: str, timeout: int, env: dict | None = None) -> dict:
        full = ["claude", "-p", "--no-session-persistence", "--output-format", "json", *argv, "--", prompt]
        kw = {"cwd": cwd, "timeout": timeout, "capture_output": True, "text": True}
        if env is not None:
            kw["env"] = env
        try:
            res = self._run(full, **kw)
        except subprocess.TimeoutExpired as e:
            raise DraftFailed(f"timeout after {timeout}s") from e
        except OSError as e:
            raise DraftFailed(f"claude could not start: {type(e).__name__}") from e
        if res.returncode != 0:
            raise DraftFailed(f"claude exited {res.returncode}")
        try:
            data = json.loads(res.stdout)
        except json.JSONDecodeError as e:
            raise DraftFailed("unreadable claude output") from e
        if data.get("is_error") or not isinstance(data.get("structured_output"), dict):
            raise DraftFailed("no structured output")
        return data["structured_output"]

    def _lean(self, system: str, schema: dict) -> list[str]:
        return ["--model", self._cfg.triage_model, "--system-prompt", system, "--strict-mcp-config",
                "--setting-sources", "", "--tools", "", "--json-schema", json.dumps(schema)]

    def triage(self, burst: list[Msg], context: list[Msg], names: dict[str, str], rules: str) -> TriageResult:
        out = self._claude(self._lean(prompts.triage_system_prompt(rules), TRIAGE_SCHEMA),
                           prompts.triage_user_prompt(context, burst, names), self._neutral_cwd, 120)
        return TriageResult(bool(out["relevant"]), str(out.get("reason", "")), out.get("trigger_ts"))

    def draft(self, burst: list[Msg], context: list[Msg], names: dict[str, str], rules: str,
              note: str = "") -> Draft:
        repo = str(self._cfg.repo_path)
        try:
            fetch = self._run(["git", "-C", repo, "fetch", "origin", "main"], timeout=120,
                              capture_output=True, text=True)
        except (subprocess.TimeoutExpired, OSError) as e:
            raise DraftFailed(f"git fetch failed: {type(e).__name__}") from e
        if fetch.returncode != 0:
            raise DraftFailed(f"git fetch exited {fetch.returncode}")
        claude_md = Path(repo) / "CLAUDE.md"
        project_rules = claude_md.read_text(encoding="utf-8") if claude_md.exists() else ""
        system = prompts.draft_prompt(rules, RO_COMMAND) + "\n\nProject instructions (CLAUDE.md):\n" + project_rules
        # No settings sources: Luka's own allow rules, hooks, plugins and MCP servers must not reach a run that
        # reads untrusted Slack text. The only tool is the read-only wrapper.
        argv = ["--model", self._cfg.draft_model, "--setting-sources", "", "--strict-mcp-config",
                "--append-system-prompt", system, "--allowedTools", ALLOWED_TOOLS, "--permission-mode", "dontAsk",
                "--json-schema", json.dumps(DRAFT_SCHEMA)]
        env = {**os.environ, "RO_REPO": repo}
        out = self._claude(argv, prompts.draft_user_prompt(context, burst, names, note), repo,
                           self._cfg.draft_timeout_seconds, env)
        text = out.get("text")
        if not isinstance(text, str) or not text.strip():
            raise DraftFailed("empty draft")
        return Draft(text, out.get("confidence", "unsure"), list(out.get("sources", [])))

    def classify_command(self, text: str, rules: str) -> dict:
        return self._claude(self._lean(prompts.command_system_prompt(rules), COMMAND_SCHEMA),
                            text, self._neutral_cwd, 120)
