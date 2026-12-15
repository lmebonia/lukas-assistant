import json
import logging
import re
from pathlib import Path

from assistant.config import EDITABLE_KEYS, INT_KEYS, Config, save_setting
from assistant.models import Msg

log = logging.getLogger(__name__)

HELP = ("ასე შეგიძლია:\n• წერილის ბმული + „ნახე“ — მოვამზადებ პასუხს\n• „X აღარ გააკეთო“ — დავიმახსოვრებ წესს\n"
        "• „რა წესები გაქვს?“ / „მე-2 წაშალე“\n• „ჭერი 20 გახადე“ — პარამეტრის შეცვლა")


def parse_link(text: str, host: str) -> tuple[str, str] | None:
    match = re.search(rf"https://{re.escape(host)}/archives/([CGD][A-Z0-9]+)/p(\d{{10}})(\d{{6}})", text)
    return (match.group(1), f"{match.group(2)}.{match.group(3)}") if match else None


def parse_thread_ts(text: str) -> str | None:
    match = re.search(r"[?&]thread_ts=(\d{10}\.\d{6})", text)
    return match.group(1) if match else None


def _strip_link(text: str) -> str:
    return re.sub(r"<?https://\S+?>?(?=\s|$)", "", text).strip()


def _confirm_blocks(question: str, payload: dict, yes_id: str, no_id: str) -> list[dict]:
    value = json.dumps(payload, ensure_ascii=False)
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": question}},
        {"type": "actions", "block_id": "confirm", "elements": [
            {"type": "button", "action_id": yes_id, "style": "primary", "value": value,
             "text": {"type": "plain_text", "text": "დაიმახსოვრე" if payload["kind"] == "rule" else "შეცვალე"}},
            {"type": "button", "action_id": no_id, "value": value, "text": {"type": "plain_text", "text": "არა"}},
        ]},
    ]


class Commands:
    def __init__(self, cfg: Config, pipeline, brain, slack, rules_path: Path, config_path: Path):
        self._cfg, self._pipeline, self._brain, self._slack = cfg, pipeline, brain, slack
        self._rules_path, self._config_path = Path(rules_path), Path(config_path)

    def _say(self, text: str, blocks: list | None = None) -> None:
        self._slack.post(self._cfg.bot_dm, text, blocks=blocks)

    def _rules(self) -> list[str]:
        if not self._rules_path.exists():
            return []
        return [line[2:] for line in self._rules_path.read_text(encoding="utf-8").splitlines() if line.startswith("- ")]

    def _write_rules(self, rules: list[str]) -> None:
        self._rules_path.write_text("".join(f"- {r}\n" for r in rules), encoding="utf-8")

    def handle(self, msg: Msg) -> None:
        link = parse_link(msg.text, self._cfg.workspace_host)
        if link:
            thread_ts = parse_thread_ts(msg.text)
            args = (link[0], link[1], _strip_link(msg.text)) + ((thread_ts,) if thread_ts else ())
            if not self._pipeline.look(*args):
                self._say("ამ ჩატში არ ვარ ან წერილი ვერ ვიპოვე")
            return
        rules = self._rules()
        cmd = self._brain.classify_command(msg.text, "\n".join(f"{i}. {r}" for i, r in enumerate(rules, 1)))
        intent = cmd.get("intent")
        log.info("command intent=%s", intent)
        if intent == "add_rule" and cmd.get("rule", "").strip():
            rule = cmd["rule"].strip()
            self._say("დავიმახსოვრო ეს წესი?", _confirm_blocks(f"დავიმახსოვრო ეს წესი?\n> {rule}",
                                                             {"kind": "rule", "rule": rule}, "rule_yes", "rule_no"))
        elif intent == "list_rules":
            self._say("\n".join(f"{i}. {r}" for i, r in enumerate(rules, 1)) or "წესები ჯერ არ მაქვს")
        elif intent == "delete_rule" and 1 <= int(cmd.get("index", 0)) <= len(rules):
            removed = rules.pop(int(cmd["index"]) - 1)
            self._write_rules(rules)
            self._say(f"წავშალე: {removed}")
        elif intent == "set_setting":
            key, value = cmd.get("key", ""), str(cmd.get("value", "")).strip()
            if key not in EDITABLE_KEYS or (key in INT_KEYS and not value.isdigit()) or not value:
                self._say(f"ამას ვერ შევცვლი ({key or '?'} = {value or '?'})")
                return
            self._say(f"შევცვალო {key} = {value}?", _confirm_blocks(
                f"შევცვალო `{key}` = `{value}`?", {"kind": "setting", "key": key, "value": value},
                "setting_yes", "setting_no"))
        else:
            self._say(HELP)

    def confirm(self, payload: dict) -> None:
        if payload.get("kind") == "rule":
            self._write_rules(self._rules() + [payload["rule"]])
        elif payload.get("kind") == "setting" and payload.get("key") in EDITABLE_KEYS:
            key, value = payload["key"], payload["value"]
            save_setting(self._config_path, key, int(value) if key in INT_KEYS else value)
        else:
            return
        self._say("✅")
