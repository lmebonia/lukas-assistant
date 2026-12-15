import logging
from datetime import date
from pathlib import Path
from typing import Callable, Protocol

from assistant.brain import DraftFailed
from assistant.config import Config
from assistant.models import Draft, Msg
from assistant.notify import notification_blocks, outcome_blocks, reply_target
from assistant.store import Store

log = logging.getLogger(__name__)
CONTEXT_SIZE = 20
CAP_TEXT = "დღის ლიმიტი ამოიწურა — მონახაზი არ მომზადდა"


class SlackPort(Protocol):
    def post(self, channel: str, text: str, blocks: list | None = None, thread_ts: str | None = None) -> str: ...
    def update(self, channel: str, ts: str, blocks: list) -> None: ...
    def history(self, channel: str, oldest: str | None, limit: int) -> list[Msg]: ...
    def replies(self, channel: str, thread_ts: str, limit: int) -> list[Msg]: ...
    def permalink(self, channel: str, ts: str) -> str: ...
    def user_name(self, user: str) -> str: ...
    def conv_label(self, channel: str) -> str: ...
    def get_message(self, channel: str, ts: str, thread_ts: str | None = None) -> Msg | None: ...


def _thread_key(msg: Msg) -> str:
    return msg.thread_ts or msg.ts


class Pipeline:
    def __init__(self, cfg: Config, store: Store, brain, slack: SlackPort, today: Callable[[], date],
                 rules_path: Path | None = None):
        self._cfg, self._store, self._brain, self._slack, self._today = cfg, store, brain, slack, today
        self._rules_path = Path(rules_path or cfg.rules_path)

    def _rules(self) -> str:
        return self._rules_path.read_text(encoding="utf-8") if self._rules_path.exists() else ""

    def _context(self, trigger: Msg, burst: list[Msg]) -> list[Msg]:
        if trigger.thread_ts:
            msgs = self._slack.replies(trigger.channel, trigger.thread_ts, CONTEXT_SIZE + len(burst))
        else:
            msgs = self._slack.history(trigger.channel, None, CONTEXT_SIZE + len(burst))
        seen = {b.ts for b in burst}
        return [x for x in msgs if x.ts not in seen][-CONTEXT_SIZE:]

    def _names(self, msgs: list[Msg]) -> dict[str, str]:
        return {u: self._slack.user_name(u) for u in {x.user for x in msgs}}

    def handle_burst(self, channel: str, burst: list[Msg]) -> None:
        if not burst:
            return
        last = burst[-1]
        try:
            context = self._context(last, burst)
            names = self._names(context + burst)
        except Exception as e:
            log.warning("slack read failed channel=%s: %s; will retry on next start", channel, type(e).__name__)
            return
        newest = max(burst, key=lambda x: float(x.ts)).ts
        try:
            if self._answered_by_luka(last, context):
                log.info("already answered by luka channel=%s", channel)
            elif last.channel_type == "mpim" or (bool(last.thread_ts)
                                                 and any(x.user == self._cfg.bot_user_id for x in context)):
                log.info("direct channel=%s msgs=%d: no triage", channel, len(burst))
                self._draft_and_notify(last, burst, context, names)
            else:
                self._triage_then_notify(channel, burst, context, names)
        except Exception as e:
            log.warning("burst failed channel=%s: %s; will retry on next start", channel, type(e).__name__)
            return
        self._store.set_last_ts(channel, newest)

    def _triage_then_notify(self, channel: str, burst: list[Msg], context: list[Msg], names: dict[str, str]) -> None:
        try:
            result = self._brain.triage(burst, context, names, self._rules())
        except DraftFailed as e:
            log.warning("triage failed channel=%s: %s", channel, e)
            self._notify(burst[-1], names, None, f"ფილტრით ვერ შემოწმდა ({e}) — თავად შეხედე")
            return
        log.info("triage channel=%s msgs=%d relevant=%s", channel, len(burst), result.relevant)
        if result.relevant:
            trigger = next((x for x in burst if x.ts == result.trigger_ts), burst[-1])
            self._draft_and_notify(trigger, burst, context, names)

    def _answered_by_luka(self, last: Msg, context: list[Msg]) -> bool:
        whole = last.channel_type in ("im", "mpim")
        key = _thread_key(last)
        return any(x.user == self._cfg.luka_id and float(x.ts) > float(last.ts)
                   and (whole or _thread_key(x) == key) for x in context)

    def look(self, channel: str, ts: str, note: str, thread_ts: str | None = None) -> bool:
        trigger = self._slack.get_message(channel, ts, thread_ts)
        if trigger is None:
            return False
        context = self._context(trigger, [trigger])
        names = self._names(context + [trigger])
        self._draft_and_notify(trigger, [trigger], context, names, note)
        return True

    def _draft_and_notify(self, trigger: Msg, burst: list[Msg], context: list[Msg], names: dict[str, str],
                          note: str = "") -> None:
        today = self._today()
        draft: Draft | None = None
        error: str | None = None
        if self._store.drafts_on(today) >= self._cfg.daily_draft_cap:
            error = CAP_TEXT
        else:
            self._store.count_draft(today)
            try:
                draft = self._brain.draft(burst, context, names, self._rules(), note)
            except DraftFailed as e:
                error = f"მონახაზი ვერ მომზადდა: {e}"
                log.warning("draft failed channel=%s ts=%s: %s", trigger.channel, trigger.ts, e)
        self._notify(trigger, names, draft, error)

    def _notify(self, trigger: Msg, names: dict[str, str], draft: Draft | None, error: str | None) -> None:
        blocks = notification_blocks(trigger, names.get(trigger.user, trigger.user),
                                     self._slack.conv_label(trigger.channel),
                                     self._slack.permalink(trigger.channel, trigger.ts),
                                     draft, error, reply_target(trigger))
        notif_ts = self._slack.post(self._cfg.bot_dm, "🔔 ახალი წერილი გელოდება", blocks=blocks)
        self._store.add_pending(notif_ts, trigger.channel, _thread_key(trigger))
        log.info("notified channel=%s ts=%s draft=%s", trigger.channel, trigger.ts, draft is not None)

    def handle_luka(self, msg: Msg) -> None:
        key = None if msg.channel_type in ("im", "mpim") else _thread_key(msg)
        for notif_ts in self._store.pending_for(msg.channel, key):
            self.close(notif_ts, "answered")

    def claim(self, notif_ts: str) -> bool:
        return self._store.claim_pending(notif_ts)

    def reopen(self, notif_ts: str) -> None:
        self._store.reopen_pending(notif_ts)

    def close(self, notif_ts: str, outcome: str, blocks: list | None = None) -> None:
        if blocks is not None:
            self._slack.update(self._cfg.bot_dm, notif_ts, outcome_blocks(blocks, outcome))
        else:
            self._slack.update(self._cfg.bot_dm, notif_ts, [{"type": "context", "elements": [
                {"type": "mrkdwn", "text": {"answered": "💬 ლუკამ თავად უპასუხა", "sent": "✅ გაიგზავნა",
                                            "skipped": "⏭ გამოტოვებულია"}[outcome]}]}])
        self._store.close_pending(notif_ts)
