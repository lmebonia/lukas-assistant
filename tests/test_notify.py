import json

from assistant.models import Draft, Msg
from assistant.notify import draft_text_from, edit_modal, notification_blocks, outcome_blocks, reply_target

SRC = Msg(channel="C1", ts="5.0", thread_ts=None, user="U_N", text="question?", channel_type="mpim")
RT = {"channel": "C1", "thread_ts": None}


def blocks(draft=None, error=None):
    return notification_blocks(SRC, "Nino", "group DM", "https://x/p5", draft, error, RT)


def action_ids(bl):
    acts = [b for b in bl if b.get("block_id") == "actions"]
    return [e["action_id"] for e in acts[0]["elements"]] if acts else []


def test_long_draft_split_and_rejoined():
    text = ("ა" * 2500 + "\n") * 2 + "b" * 1998
    bl = blocks(Draft(text, "checked", []))
    sections = [b for b in bl if str(b.get("block_id", "")).startswith("draft_")]
    assert len(sections) == 3
    assert all(len(s["text"]["text"]) <= 2900 for s in sections)
    assert draft_text_from(bl) == text


def test_buttons_carry_reply_target():
    bl = blocks(Draft("hi", "checked", []))
    assert action_ids(bl) == ["send", "edit", "skip"]
    acts = next(b for b in bl if b.get("block_id") == "actions")
    assert all(json.loads(e["value"]) == RT for e in acts["elements"])


def test_no_draft_only_skip():
    bl = blocks(None, "დღის ლიმიტი ამოიწურა")
    assert action_ids(bl) == ["skip"]
    assert "დღის ლიმიტი ამოიწურა" in json.dumps(bl, ensure_ascii=False)


def test_unsure_marker():
    assert "⚠️" in json.dumps(blocks(Draft("hi", "unsure", [])), ensure_ascii=False)
    assert "⚠️" not in json.dumps(blocks(Draft("hi", "checked", [])), ensure_ascii=False)


def test_outcome_removes_actions():
    bl = outcome_blocks(blocks(Draft("hi", "checked", [])), "sent")
    assert action_ids(bl) == []
    assert "✅" in json.dumps(bl, ensure_ascii=False)
    assert draft_text_from(bl) == "hi"


def test_edit_modal_prefilled():
    v = edit_modal("draft text", "meta")
    assert v["callback_id"] == "edit_draft" and v["private_metadata"] == "meta"
    el = v["blocks"][0]["element"]
    assert v["blocks"][0]["block_id"] == "draft" and el["action_id"] == "text" and el["initial_value"] == "draft text"


def test_reply_target():
    assert reply_target(Msg("C1", "9.0", "7.0", "U", "x", channel_type="channel")) == {"channel": "C1", "thread_ts": "7.0"}
    assert reply_target(Msg("C1", "9.0", None, "U", "x", channel_type="channel")) == {"channel": "C1", "thread_ts": "9.0"}
    assert reply_target(Msg("C1", "9.0", None, "U", "x", channel_type="group")) == {"channel": "C1", "thread_ts": "9.0"}
    assert reply_target(Msg("G1", "9.0", None, "U", "x", channel_type="mpim")) == {"channel": "G1", "thread_ts": None}
    assert reply_target(Msg("G1", "9.0", "8.0", "U", "x", channel_type="mpim")) == {"channel": "G1", "thread_ts": "8.0"}


def test_long_draft_has_no_edit_button():
    bl = blocks(Draft("x" * 3001, "checked", []))
    assert action_ids(bl) == ["send", "skip"]
    assert "ძალიან გრძელია" in json.dumps(bl, ensure_ascii=False)


def test_draft_cannot_ping_channel_or_hide_links():
    from assistant.notify import safe_text
    text = "ok <!channel> <!here|here> see <https://evil.example/x|PTS-1234> and <https://jira.example/a>"
    out = safe_text(text)
    assert "<!" not in out
    assert "https://evil.example/x" in out and "|PTS-1234>" not in out
    bl = blocks(Draft(text, "checked", []))
    assert "<!channel>" not in json.dumps(bl) and draft_text_from(bl) == out
