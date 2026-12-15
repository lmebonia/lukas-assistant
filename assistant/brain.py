import json
import subprocess
import tempfile
from typing import Callable

from assistant import prompts
from assistant.config import Config
from assistant.models import Draft, Msg, TriageResult

ALLOWED_TOOLS = ("Read,Grep,Glob,Bash(git show:*),Bash(git grep:*),Bash(git log:*),"
                 "Bash(acli jira workitem view:*),Bash(acli jira workitem search:*)")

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

    def _claude(self, argv: list[str], prompt: str, cwd: str, timeout: int) -> dict:
        full = ["claude", "-p", "--no-session-persistence", "--output-format", "json", *argv, "--", prompt]
        try:
            res = self._run(full, cwd=cwd, timeout=timeout, capture_output=True, text=True)
        except subprocess.TimeoutExpired as e:
            raise DraftFailed(f"timeout after {timeout}s") from e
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
        self._run(["git", "fetch", "origin", "main"], cwd=repo, timeout=120, capture_output=True, text=True)
        argv = ["--model", self._cfg.draft_model, "--append-system-prompt", prompts.draft_prompt(rules),
                "--allowedTools", ALLOWED_TOOLS, "--permission-mode", "dontAsk",
                "--json-schema", json.dumps(DRAFT_SCHEMA)]
        out = self._claude(argv, prompts.draft_user_prompt(context, burst, names, note), repo,
                           self._cfg.draft_timeout_seconds)
        return Draft(str(out["text"]), out.get("confidence", "unsure"), list(out.get("sources", [])))

    def classify_command(self, text: str, rules: str) -> dict:
        return self._claude(self._lean(prompts.command_system_prompt(rules), COMMAND_SCHEMA),
                            text, self._neutral_cwd, 120)
