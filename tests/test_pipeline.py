from datetime import date
from pathlib import Path

from assistant.brain import DraftFailed
from assistant.config import load_config
from assistant.notify import draft_text_from
from assistant.pipeline import Pipeline
from assistant.store import Store
from tests.fakes import FakeBrain, FakeSlack, m

CFG = load_config(Path(__file__).resolve().parent.parent / "config.toml")
DAY = date(2026, 12, 15)


def make(tmp_path, brain=None, slack=None):
    store = Store(tmp_path / "s.sqlite")
    brain = brain or FakeBrain()
    slack = slack or FakeSlack()
    rules = tmp_path / "rules.md"
    rules.write_text("")
    return Pipeline(CFG, store, brain, slack, today=lambda: DAY, rules_path=rules), store, brain, slack


def test_irrelevant_burst_no_post(tmp_path):
    p, store, brain, slack = make(tmp_path, FakeBrain(relevant=False))
    p.handle_burst("C1", [m("1.0"), m("2.0")])
    assert slack.posts == [] and brain.draft_calls == 0
    assert store.last_ts("C1") == "2.0"


def test_relevant_burst_posts_draft_to_bot_dm(tmp_path):
    p, store, brain, slack = make(tmp_path)
    p.handle_burst("C1", [m("1.0")])
    assert len(slack.posts) == 1
    post = slack.posts[0]
    assert post["channel"] == CFG.bot_dm
    assert draft_text_from(post["blocks"]) == "reply"
    assert store.drafts_on(DAY) == 1
    assert store.pending_for("C1", "1.0") == [post["ts"]]


def test_cap_reached_posts_notice_without_draft_and_no_claude_call(tmp_path):
    p, store, brain, slack = make(tmp_path)
    for _ in range(CFG.daily_draft_cap):
        store.count_draft(DAY)
    p.handle_burst("C1", [m("1.0")])
    assert brain.draft_calls == 0
    assert draft_text_from(slack.posts[0]["blocks"]) == ""
    assert "ლიმიტი" in str(slack.posts[0]["blocks"])
    assert store.drafts_on(DAY) == CFG.daily_draft_cap


def test_draft_failure_still_notifies(tmp_path):
    p, store, brain, slack = make(tmp_path, FakeBrain(fail=DraftFailed("timeout after 300s")))
    p.handle_burst("C1", [m("1.0")])
    assert len(slack.posts) == 1
    assert "timeout" in str(slack.posts[0]["blocks"])
    assert store.drafts_on(DAY) == 1


def test_luka_reply_closes_only_same_thread_in_channel(tmp_path):
    p, store, brain, slack = make(tmp_path)
    p.handle_burst("C1", [m("1.0")])
    p.handle_burst("C1", [m("2.0", thread_ts="1.5")])
    p.handle_luka(m("3.0", user=CFG.luka_id, thread_ts="1.5"))
    assert len(slack.updates) == 1
    assert store.pending_for("C1", "1.0") != [] and store.pending_for("C1", "1.5") == []


def test_luka_reply_closes_all_in_mpim(tmp_path):
    p, store, brain, slack = make(tmp_path)
    p.handle_burst("G1", [m("1.0", channel="G1", channel_type="mpim")])
    p.handle_burst("G1", [m("2.0", channel="G1", channel_type="mpim", thread_ts="1.0")])
    p.handle_luka(m("3.0", user=CFG.luka_id, channel="G1", channel_type="mpim"))
    assert len(slack.updates) == 2
    assert store.pending_for("G1", None) == []


def test_look_skips_triage(tmp_path):
    msg = m("7.0")
    p, store, brain, slack = make(tmp_path, slack=FakeSlack(messages={("C1", "7.0"): msg}))
    p.look("C1", "7.0", note="შეხედე")
    assert brain.triage_calls == 0 and brain.draft_calls == 1
    assert len(slack.posts) == 1


def test_group_dm_skips_triage_and_always_drafts(tmp_path):
    p, store, brain, slack = make(tmp_path, FakeBrain(relevant=False))
    p.handle_burst("G1", [m("1.0", channel="G1", channel_type="mpim"), m("2.0", channel="G1", channel_type="mpim")])
    assert brain.triage_calls == 0 and brain.draft_calls == 1
    assert len(slack.posts) == 1
    assert store.pending_for("G1", "2.0") == [slack.posts[0]["ts"]]


def test_thread_where_bot_replied_skips_triage(tmp_path):
    parent = m("1.0", user="U_AKAKI")
    bot_reply = m("2.0", user=CFG.bot_user_id, thread_ts="1.0")
    reply = m("3.0", user="U_AKAKI", thread_ts="1.0")
    slack = FakeSlack(history={"C1": [parent, bot_reply, reply]})
    p, store, brain, slack = make(tmp_path, FakeBrain(relevant=False), slack=slack)
    p.handle_burst("C1", [reply])
    assert brain.triage_calls == 0 and brain.draft_calls == 1
    assert len(slack.posts) == 1


class TriageFails(FakeBrain):
    def triage(self, burst, context, names, rules):
        raise DraftFailed("claude exited 1")


class BrokenSlack(FakeSlack):
    def history(self, channel, oldest, limit):
        raise RuntimeError("ratelimited")


def test_triage_failure_notifies_with_skip_only(tmp_path):
    p, store, brain, slack = make(tmp_path, TriageFails())
    p.handle_burst("C1", [m("1.0")])
    assert len(slack.posts) == 1 and "ვერ შემოწმდა" in str(slack.posts[0]["blocks"])
    assert draft_text_from(slack.posts[0]["blocks"]) == ""
    assert store.last_ts("C1") == "1.0"


def test_slack_error_keeps_cursor_for_retry(tmp_path):
    p, store, brain, slack = make(tmp_path, slack=BrokenSlack())
    p.handle_burst("C1", [m("1.0")])
    assert store.last_ts("C1") is None and slack.posts == []


def test_burst_already_answered_by_luka_is_dropped(tmp_path):
    q = m("1.0", channel="G1", channel_type="mpim")
    answer = m("2.0", user=CFG.luka_id, channel="G1", channel_type="mpim")
    p, store, brain, slack = make(tmp_path, slack=FakeSlack(history={"G1": [q, answer]}))
    p.handle_burst("G1", [q])
    assert brain.draft_calls == 0 and slack.posts == []
    assert store.last_ts("G1") == "1.0"


def test_luka_answer_in_other_thread_does_not_drop(tmp_path):
    q = m("1.0")
    other = m("2.0", user=CFG.luka_id, thread_ts="0.5")
    p, store, brain, slack = make(tmp_path, slack=FakeSlack(history={"C1": [q, other]}))
    p.handle_burst("C1", [q])
    assert brain.draft_calls == 1
