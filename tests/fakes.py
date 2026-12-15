from assistant.models import Draft, Msg, TriageResult


class FakeSlack:
    def __init__(self, history=None, messages=None):
        self.posts, self.updates = [], []
        self._history = history or {}
        self._messages = messages or {}
        self._n = 0

    def post(self, channel, text, blocks=None, thread_ts=None):
        self._n += 1
        ts = f"900.{self._n}"
        self.posts.append(dict(channel=channel, text=text, blocks=blocks, thread_ts=thread_ts, ts=ts))
        return ts

    def update(self, channel, ts, blocks):
        self.updates.append(dict(channel=channel, ts=ts, blocks=blocks))

    def history(self, channel, oldest, limit):
        return self._history.get(channel, [])[-limit:]

    def replies(self, channel, thread_ts, limit):
        return [m for m in self._history.get(channel, []) if m.thread_ts == thread_ts][-limit:]

    def permalink(self, channel, ts):
        return f"https://azry.slack.com/archives/{channel}/p{ts.replace('.', '')}"

    def user_name(self, user):
        return {"U_N": "Nino"}.get(user, user)

    def conv_label(self, channel):
        return f"#{channel}"

    def get_message(self, channel, ts, thread_ts=None):
        return self._messages.get((channel, ts))


class FakeBrain:
    def __init__(self, relevant=True, draft=None, fail=None):
        self.relevant, self._draft, self._fail = relevant, draft or Draft("reply", "checked", []), fail
        self.triage_calls, self.draft_calls = 0, 0

    def triage(self, burst, context, names, rules):
        self.triage_calls += 1
        return TriageResult(self.relevant, "r", burst[-1].ts if self.relevant else None)

    def draft(self, burst, context, names, rules, note=""):
        self.draft_calls += 1
        if self._fail:
            raise self._fail
        return self._draft


def m(ts, user="U_N", channel="C1", thread_ts=None, text="q?", channel_type="channel"):
    return Msg(channel=channel, ts=ts, thread_ts=thread_ts, user=user, text=text, channel_type=channel_type)
