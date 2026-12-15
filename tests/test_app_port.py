from pathlib import Path

from assistant.app import BoltSlackPort, catch_up
from assistant.config import load_config
from assistant.store import Store

CFG = load_config(Path(__file__).resolve().parent.parent / "config.toml")


class Client:
    def __init__(self, history=None, replies=None, fail=()):
        self._history, self._replies, self._fail = history or {}, replies or {}, set(fail)

    def conversations_info(self, channel):
        return {"channel": {"is_private": True}}

    def conversations_history(self, channel, limit, oldest=None, latest=None, inclusive=None):
        if channel in self._fail:
            raise RuntimeError("ratelimited")
        msgs = self._history.get(channel, [])
        if latest:
            msgs = [m for m in msgs if m["ts"] == latest]
        return {"messages": list(reversed(msgs))[:limit]}

    def conversations_replies(self, channel, ts, limit, oldest=None, latest=None, inclusive=None):
        msgs = self._replies.get((channel, ts), [])
        if latest:
            msgs = [m for m in msgs if m["ts"] == latest]
        return {"messages": msgs[:limit]}

    def users_conversations(self, types, limit, cursor=None):
        return {"channels": [{"id": c} for c in self._history], "response_metadata": {}}


def test_get_message_finds_thread_reply():
    parent = {"ts": "1.0", "user": "U_A", "text": "p"}
    reply = {"ts": "3.0", "user": "U_A", "text": "r", "thread_ts": "1.0"}
    port = BoltSlackPort(Client(history={"C1": [parent]}, replies={("C1", "1.0"): [parent, reply]}), CFG)
    msg = port.get_message("C1", "3.0", thread_ts="1.0")
    assert msg is not None and msg.text == "r" and msg.thread_ts == "1.0"


def test_catch_up_includes_new_thread_replies_and_survives_failing_channel(tmp_path):
    parent = {"ts": "100.0", "user": "U_A", "text": "p", "thread_ts": "100.0", "latest_reply": "300.0"}
    reply = {"ts": "300.0", "user": "U_A", "text": "r", "thread_ts": "100.0"}
    client = Client(history={"C_BAD": [], "C1": [parent]}, replies={("C1", "100.0"): [parent, reply]}, fail={"C_BAD"})
    store = Store(tmp_path / "s.sqlite")
    store.set_last_ts("C1", "200.0")
    routed = []
    catch_up(client, BoltSlackPort(client, CFG), store, CFG, routed.append)
    assert [m.ts for m in routed] == ["300.0"]
