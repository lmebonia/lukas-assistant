import json
import logging
import re
import os
import queue
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from assistant.brain import ClaudeRunner
from assistant.commands import Commands
from assistant.config import Config, load_config
from assistant.debounce import Debouncer
from assistant.models import Msg
from assistant.notify import draft_text_from
from assistant.pipeline import Pipeline
from assistant.prefilter import classify
from assistant.secrets import keychain_get
from assistant.store import Store

log = logging.getLogger("assistant")
PROJECT = Path(__file__).resolve().parent.parent
CATCHUP_SECONDS = 24 * 3600
CATCHUP_LIMIT = 30


def is_luka(body: dict, cfg: Config) -> bool:
    return (body.get("user") or {}).get("id") == cfg.luka_id


def to_msg(raw: dict, channel: str, channel_type: str) -> Msg:
    return Msg(channel=channel, ts=raw["ts"], thread_ts=raw.get("thread_ts") if raw.get("thread_ts") != raw["ts"] else None,
               user=raw.get("user", ""), text=raw.get("text", ""), is_bot=bool(raw.get("bot_id")),
               subtype=raw.get("subtype"), channel_type=channel_type)


class BoltSlackPort:
    """SlackPort over slack_sdk's WebClient."""

    def __init__(self, client, cfg: Config):
        self._c, self._cfg = client, cfg
        self._names: dict[str, str] = {}
        self._types: dict[str, str] = {}
        self._labels: dict[str, str] = {}

    def channel_type(self, channel: str) -> str:
        if channel not in self._types:
            info = self._c.conversations_info(channel=channel)["channel"]
            self._types[channel] = ("im" if info.get("is_im") else "mpim" if info.get("is_mpim")
                                    else "group" if info.get("is_private") else "channel")
        return self._types[channel]

    def post(self, channel, text, blocks=None, thread_ts=None):
        kw = {"channel": channel, "text": text}
        if blocks is not None:
            kw["blocks"] = blocks
        if thread_ts:
            kw["thread_ts"] = thread_ts
        return self._c.chat_postMessage(**kw)["ts"]

    def update(self, channel, ts, blocks):
        self._c.chat_update(channel=channel, ts=ts, blocks=blocks, text="🔔")

    def history(self, channel, oldest, limit):
        kw = {"channel": channel, "limit": limit}
        if oldest:
            kw["oldest"] = oldest
        raw = self._c.conversations_history(**kw)["messages"]
        ctype = self.channel_type(channel)
        return sorted((to_msg(r, channel, ctype) for r in raw), key=lambda m: float(m.ts))

    def replies(self, channel, thread_ts, limit):
        raw = self._c.conversations_replies(channel=channel, ts=thread_ts, limit=limit)["messages"]
        ctype = self.channel_type(channel)
        return [Msg(channel, r["ts"], thread_ts, r.get("user", ""), r.get("text", ""), bool(r.get("bot_id")),
                    r.get("subtype"), ctype) for r in raw][-limit:]

    def permalink(self, channel, ts):
        return self._c.chat_getPermalink(channel=channel, message_ts=ts)["permalink"]

    def user_name(self, user):
        if user not in self._names:
            try:
                u = self._c.users_info(user=user)["user"]
                self._names[user] = u.get("profile", {}).get("display_name") or u.get("real_name") or user
            except Exception:
                self._names[user] = user
        return self._names[user]

    def conv_label(self, channel):
        if channel not in self._labels:
            info = self._c.conversations_info(channel=channel)["channel"]
            if info.get("is_mpim") or info.get("is_im"):
                self._labels[channel] = "ჯგუფური ჩატი" if info.get("is_mpim") else "პირადი ჩატი"
            else:
                self._labels[channel] = "#" + info.get("name", channel)
        return self._labels[channel]

    def get_message(self, channel, ts, thread_ts=None):
        try:
            ctype = self.channel_type(channel)
            if thread_ts and thread_ts != ts:
                raw = self._c.conversations_replies(channel=channel, ts=thread_ts, oldest=ts, latest=ts,
                                                    inclusive=True, limit=2)["messages"]
            else:
                raw = self._c.conversations_history(channel=channel, latest=ts, oldest=ts, inclusive=True,
                                                    limit=1)["messages"]
            raw = [r for r in raw if r["ts"] == ts]
        except Exception as e:
            log.info("get_message failed channel=%s: %s", channel, type(e).__name__)
            return None
        return to_msg(raw[0], channel, ctype) if raw else None


def catch_up(client, port: BoltSlackPort, store: Store, cfg: Config, route) -> None:
    """Replays what arrived while the daemon was off: top-level messages and replies in active threads."""
    cursor = None
    while True:
        resp = client.users_conversations(types="public_channel,private_channel,mpim,im", limit=200,
                                          **({"cursor": cursor} if cursor else {}))
        for conv in resp["channels"]:
            ch = conv["id"]
            try:
                oldest = store.last_ts(ch) or f"{time.time() - CATCHUP_SECONDS:.6f}"
                ctype = port.channel_type(ch)
                raw = client.conversations_history(channel=ch, oldest=oldest, limit=CATCHUP_LIMIT)["messages"]
                found = []
                for r in raw:
                    if float(r["ts"]) > float(oldest):
                        found.append(to_msg(r, ch, ctype))
                    if r.get("latest_reply") and float(r["latest_reply"]) > float(oldest):
                        replies = client.conversations_replies(channel=ch, ts=r["ts"], oldest=oldest,
                                                               limit=CATCHUP_LIMIT)["messages"]
                        found += [to_msg(x, ch, ctype) for x in replies
                                  if x["ts"] != r["ts"] and float(x["ts"]) > float(oldest)]
                for msg in sorted(found, key=lambda m: float(m.ts))[-CATCHUP_LIMIT:]:
                    if classify(msg, cfg) != "command":
                        route(msg)
            except Exception as e:
                log.warning("catch-up failed channel=%s: %s", ch, type(e).__name__)
        cursor = resp.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break
    log.info("catch-up done")


class Handlers:
    """Interactive actions and modal submissions. Only Luka's clicks do anything."""

    def __init__(self, cfg: Config, pipeline, commands, client, on_setting_changed=lambda: None):
        self._cfg, self._pipeline, self._commands, self._c = cfg, pipeline, commands, client
        self._on_setting_changed = on_setting_changed

    def on_action(self, body: dict) -> None:
        if not is_luka(body, self._cfg):
            log.warning("ignored action from user=%s", (body.get("user") or {}).get("id"))
            return
        action = body["actions"][0]
        aid, value = action["action_id"], json.loads(action.get("value") or "{}")
        notif_ts = body["container"]["message_ts"]
        blocks = body.get("message", {}).get("blocks", [])
        if aid == "send":
            self._send(notif_ts, value, draft_text_from(blocks), blocks)
        elif aid == "skip":
            self._pipeline.close(notif_ts, "skipped", blocks)
        elif aid == "edit":
            from assistant.notify import edit_modal
            meta = json.dumps({"reply_to": value, "notif_ts": notif_ts})
            self._c.views_open(trigger_id=body["trigger_id"], view=edit_modal(draft_text_from(blocks), meta))
        elif aid in ("rule_yes", "setting_yes"):
            self._commands.confirm(value)
            self._c.chat_update(channel=self._cfg.bot_dm, ts=notif_ts, text="✅ შენახულია", blocks=[])
            if aid == "setting_yes":
                self._on_setting_changed()
        elif aid in ("rule_no", "setting_no"):
            self._c.chat_update(channel=self._cfg.bot_dm, ts=notif_ts, text="გაუქმდა", blocks=[])

    def on_view_submit(self, body: dict) -> None:
        if not is_luka(body, self._cfg):
            log.warning("ignored modal from user=%s", (body.get("user") or {}).get("id"))
            return
        meta = json.loads(body["view"]["private_metadata"])
        text = body["view"]["state"]["values"]["draft"]["text"]["value"]
        blocks = [{"type": "section", "block_id": "draft_0", "text": {"type": "mrkdwn", "text": text}}]
        self._send(meta["notif_ts"], meta["reply_to"], text, blocks)

    def _send(self, notif_ts: str, reply_to: dict, text: str, blocks: list) -> None:
        if not self._pipeline.claim(notif_ts):
            log.info("notification %s already handled; not sending again", notif_ts)
            return
        try:
            self._c.chat_postMessage(channel=reply_to["channel"], text=text,
                                     **({"thread_ts": reply_to["thread_ts"]} if reply_to.get("thread_ts") else {}))
        except Exception as e:
            self._pipeline.reopen(notif_ts)
            log.warning("send failed channel=%s: %s", reply_to["channel"], type(e).__name__)
            self._c.chat_postMessage(channel=self._cfg.bot_dm, text=f"⚠️ ვერ გაიგზავნა ({type(e).__name__}) — სცადე ისევ")
            return
        self._pipeline.close(notif_ts, "sent", blocks)
        log.info("sent reply channel=%s", reply_to["channel"])


def _setup_logging() -> None:
    path = Path.home() / "Library/Logs/lukas-assistant.log"
    logging.basicConfig(filename=path, level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for noisy in ("slack_bolt", "slack_sdk", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main() -> None:
    from slack_bolt import App
    from slack_bolt.adapter.socket_mode import SocketModeHandler

    _setup_logging()
    config_path = PROJECT / "config.toml"
    cfg = load_config(config_path)
    app = App(token=keychain_get("pts-slack-bot"))
    port = BoltSlackPort(app.client, cfg)
    store = Store(cfg.db_path)
    brain = ClaudeRunner(cfg)
    tz = ZoneInfo(cfg.tz)
    pipeline = Pipeline(cfg, store, brain, port, today=lambda: datetime.now(tz).date())
    commands = Commands(cfg, pipeline, brain, port, cfg.rules_path, config_path)
    work: queue.Queue = queue.Queue()
    debouncer = Debouncer(cfg.quiet_seconds, lambda ch, burst: work.put(lambda: pipeline.handle_burst(ch, burst)))

    def restart() -> None:
        port.post(cfg.bot_dm, "🔄 ახალი პარამეტრით ვიტვირთები")
        log.info("restarting for new settings")
        os._exit(0)

    handlers = Handlers(cfg, pipeline, commands, app.client, on_setting_changed=restart)

    def route(msg: Msg) -> None:
        kind = classify(msg, cfg)
        if kind == "candidate":
            debouncer.add(msg, time.time())
        elif kind == "luka":
            work.put(lambda: pipeline.handle_luka(msg))
        elif kind == "command":
            work.put(lambda: commands.handle(msg))

    @app.event("message")
    def on_message(event, ack=None):
        if event.get("subtype") in ("message_changed", "message_deleted"):
            return
        route(to_msg(event, event["channel"], event.get("channel_type", "channel")))

    @app.action(re.compile(r"^(send|edit|skip|rule_yes|rule_no|setting_yes|setting_no)$"))
    def on_action(ack, body):
        ack()
        handlers.on_action(body)

    @app.view("edit_draft")
    def on_view(ack, body):
        ack()
        handlers.on_view_submit(body)

    def worker() -> None:
        while True:
            job = work.get()
            try:
                job()
            except Exception:
                log.exception("job failed")

    def ticker() -> None:
        while True:
            time.sleep(1)
            debouncer.tick(time.time())

    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=ticker, daemon=True).start()
    try:
        catch_up(app.client, port, store, cfg, route)
    except Exception as e:
        log.warning("catch-up failed: %s", type(e).__name__)
    log.info("starting socket mode")
    SocketModeHandler(app, keychain_get("pts-slack-bot-app")).start()
