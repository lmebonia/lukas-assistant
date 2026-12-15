from pathlib import Path
import shutil

from assistant.commands import Commands, parse_link
from assistant.config import load_config
from tests.fakes import FakeSlack, m

ROOT = Path(__file__).resolve().parent.parent
CFG = load_config(ROOT / "config.toml")
HOST = CFG.workspace_host


class FakePipeline:
    def __init__(self, found=True):
        self.found, self.looks = found, []

    def look(self, channel, ts, note, thread_ts=None):
        self.looks.append((channel, ts, note) + ((thread_ts,) if thread_ts else ()))
        return self.found


class FakeBrain:
    def __init__(self, result):
        self.result, self.calls = result, 0

    def classify_command(self, text, rules):
        self.calls += 1
        return self.result


def intent(name, **kw):
    base = {"intent": name, "rule": "", "index": 0, "key": "", "value": ""}
    base.update(kw)
    return base


def make(tmp_path, brain_result=None, found=True):
    rules = tmp_path / "rules.md"
    rules.write_text("- პირველი\n- მეორე\n- მესამე\n", encoding="utf-8")
    config = tmp_path / "config.toml"
    shutil.copy(ROOT / "config.toml", config)
    slack, pipe, brain = FakeSlack(), FakePipeline(found), FakeBrain(brain_result or intent("other"))
    return Commands(CFG, pipe, brain, slack, rules, config), slack, pipe, brain, rules, config


def luka(text):
    return m("1.0", user=CFG.luka_id, channel=CFG.bot_dm, text=text, channel_type="im")


def test_parse_link_variants():
    assert parse_link(f"ნახე https://{HOST}/archives/C058BJ7ET2R/p1797329318546139 x", HOST) == ("C058BJ7ET2R", "1797329318.546139")
    assert parse_link(f"<https://{HOST}/archives/C1/p1797329318546139?thread_ts=1797329000.000100&cid=C1>", HOST) == ("C1", "1797329318.546139")
    assert parse_link("https://other.slack.com/archives/C1/p1797329318546139", HOST) is None
    assert parse_link("no link here", HOST) is None


def test_link_runs_look_with_note(tmp_path):
    c, slack, pipe, brain, *_ = make(tmp_path)
    c.handle(luka(f"https://{HOST}/archives/C1/p1797329318546139 ნახე, აკაკის ეკითხება"))
    assert pipe.looks == [("C1", "1797329318.546139", "ნახე, აკაკის ეკითხება")]
    assert brain.calls == 0


def test_unknown_conversation_reply(tmp_path):
    c, slack, *_ = make(tmp_path, found=False)
    c.handle(luka(f"https://{HOST}/archives/C9/p1797329318546139"))
    assert "ამ ჩატში არ ვარ" in slack.posts[-1]["text"]


def test_add_rule_needs_confirmation(tmp_path):
    c, slack, pipe, brain, rules, _ = make(tmp_path, intent("add_rule", rule="ფეხბურთი არ გვეხება"))
    before = rules.read_text(encoding="utf-8")
    c.handle(luka("ფეხბურთზე აღარ მომწერო"))
    assert rules.read_text(encoding="utf-8") == before
    ids = [e["action_id"] for b in slack.posts[-1]["blocks"] if b["type"] == "actions" for e in b["elements"]]
    assert ids == ["rule_yes", "rule_no"]
    c.confirm({"kind": "rule", "rule": "ფეხბურთი არ გვეხება"})
    assert rules.read_text(encoding="utf-8").endswith("- ფეხბურთი არ გვეხება\n")


def test_list_rules(tmp_path):
    c, slack, *_ = make(tmp_path, intent("list_rules"))
    c.handle(luka("რა წესები გაქვს?"))
    assert "1. პირველი" in slack.posts[-1]["text"] and "3. მესამე" in slack.posts[-1]["text"]


def test_delete_rule_by_index(tmp_path):
    c, slack, pipe, brain, rules, _ = make(tmp_path, intent("delete_rule", index=2))
    c.handle(luka("მე-2 წაშალე"))
    assert rules.read_text(encoding="utf-8") == "- პირველი\n- მესამე\n"
    assert "მეორე" in slack.posts[-1]["text"]


def test_set_setting_rejects_unknown_key(tmp_path):
    c, slack, *_ = make(tmp_path, intent("set_setting", key="repo_path", value="/tmp"))
    c.handle(luka("repo შეცვალე"))
    assert not any(b["type"] == "actions" for b in slack.posts[-1]["blocks"] or [])


def test_set_setting_rejects_non_int_cap(tmp_path):
    c, slack, *_ = make(tmp_path, intent("set_setting", key="daily_draft_cap", value="ბევრი"))
    c.handle(luka("ჭერი ბევრი"))
    assert not any(b["type"] == "actions" for b in slack.posts[-1]["blocks"] or [])


def test_set_setting_confirmed_writes_config(tmp_path):
    c, slack, pipe, brain, rules, config = make(tmp_path, intent("set_setting", key="daily_draft_cap", value="20"))
    c.handle(luka("ჭერი 20 გახადე"))
    assert load_config(config).daily_draft_cap == 15
    c.confirm({"kind": "setting", "key": "daily_draft_cap", "value": "20"})
    assert load_config(config).daily_draft_cap == 20


def test_parse_link_keeps_thread_ts():
    from assistant.commands import parse_thread_ts
    link = f"<https://{HOST}/archives/C1/p1797330710657759?thread_ts=1797329468.218059&cid=C1>"
    assert parse_thread_ts(link) == "1797329468.218059"
    assert parse_thread_ts(f"https://{HOST}/archives/C1/p1797330710657759") is None


def test_link_to_thread_reply_passes_thread_ts(tmp_path):
    c, slack, pipe, *_ = make(tmp_path)
    c.handle(luka(f"https://{HOST}/archives/C1/p1797330710657759?thread_ts=1797329468.218059&cid=C1 ნახე"))
    assert pipe.looks == [("C1", "1797330710.657759", "ნახე", "1797329468.218059")]
