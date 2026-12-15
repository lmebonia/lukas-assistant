import json
from pathlib import Path

from assistant.app import Handlers, is_luka
from assistant.config import load_config

CFG = load_config(Path(__file__).resolve().parent.parent / "config.toml")
DRAFT_BLOCKS = [{"type": "section", "block_id": "draft_0", "text": {"type": "mrkdwn", "text": "ლუკა გირჩევს X"}},
                {"type": "actions", "block_id": "actions", "elements": []}]
REPLY_TO = {"channel": "C1", "thread_ts": "5.0"}


class FakeClient:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def call(**kw):
            self.calls.append((name, kw))
            return {"ok": True, "ts": "999.1"}
        return call

    def names(self):
        return [c[0] for c in self.calls]


class FakePipeline:
    def __init__(self):
        self.closed = []

    def close(self, notif_ts, outcome, blocks=None):
        self.closed.append((notif_ts, outcome))


def body(user, action_id="send", value=REPLY_TO):
    return {"user": {"id": user}, "trigger_id": "t", "container": {"channel_id": CFG.bot_dm, "message_ts": "800.1"},
            "message": {"ts": "800.1", "blocks": DRAFT_BLOCKS},
            "actions": [{"action_id": action_id, "value": json.dumps(value)}]}


def handlers():
    client, pipe = FakeClient(), FakePipeline()
    return Handlers(CFG, pipe, commands=None, client=client), client, pipe


def test_is_luka_only_for_luka():
    assert is_luka({"user": {"id": CFG.luka_id}}, CFG)
    assert not is_luka({"user": {"id": "U_NINO"}}, CFG)
    assert not is_luka({}, CFG)


def test_send_from_other_user_posts_nothing():
    h, client, pipe = handlers()
    h.on_action(body("U_NINO"))
    assert client.calls == [] and pipe.closed == []


def test_send_from_luka_posts_draft_to_target():
    h, client, pipe = handlers()
    h.on_action(body(CFG.luka_id))
    name, kw = client.calls[0]
    assert name == "chat_postMessage"
    assert kw["channel"] == "C1" and kw["thread_ts"] == "5.0" and kw["text"] == "ლუკა გირჩევს X"
    assert pipe.closed == [("800.1", "sent")]


def test_edit_submit_from_other_user_posts_nothing():
    h, client, pipe = handlers()
    view = {"private_metadata": json.dumps({"reply_to": REPLY_TO, "notif_ts": "800.1"}),
            "state": {"values": {"draft": {"text": {"value": "edited"}}}}}
    h.on_view_submit({"user": {"id": "U_NINO"}, "view": view})
    assert client.calls == []
