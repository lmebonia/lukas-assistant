import json
import re
from typing import Literal

from assistant.models import Draft, Msg

CHUNK = 2900
EDIT_LIMIT = 3000
_SPECIAL = re.compile(r"<!([^>|]*)(\|[^>]*)?>")
_LABELLED_LINK = re.compile(r"<(https?://[^>|]+)\|([^>]*)>")


def safe_text(text: str) -> str:
    """No @channel/@here pings, and every link shows its real address."""
    text = _SPECIAL.sub(lambda m: m.group(1).split("^")[0], text)
    return _LABELLED_LINK.sub(lambda m: f"{m.group(2)} ({m.group(1)})", text)
OUTCOME_TEXT = {"sent": "✅ გაიგზავნა", "skipped": "⏭ გამოტოვებულია", "answered": "💬 ლუკამ თავად უპასუხა"}


def reply_target(trigger: Msg) -> dict:
    if trigger.thread_ts:
        return {"channel": trigger.channel, "thread_ts": trigger.thread_ts}
    if trigger.channel_type in ("channel", "group"):
        return {"channel": trigger.channel, "thread_ts": trigger.ts}
    return {"channel": trigger.channel, "thread_ts": None}


def _context(text: str) -> dict:
    return {"type": "context", "elements": [{"type": "mrkdwn", "text": text}]}


def _button(action_id: str, label: str, value: str, style: str | None = None) -> dict:
    b = {"type": "button", "action_id": action_id, "text": {"type": "plain_text", "text": label}, "value": value}
    if style:
        b["style"] = style
    return b


def notification_blocks(src: Msg, author_name: str, conv_label: str, permalink: str, draft: Draft | None,
                        error: str | None, reply_to: dict) -> list[dict]:
    quote = src.text if len(src.text) <= 500 else src.text[:500] + "…"
    blocks: list[dict] = [
        {"type": "section", "text": {"type": "mrkdwn", "text": f"🔔 *{author_name}* — {conv_label}  <{permalink}|წერილი>"}},
        {"type": "section", "text": {"type": "mrkdwn", "text": "> " + quote.replace("\n", "\n> ")}},
    ]
    text = safe_text(draft.text) if draft is not None else ""
    if draft is not None:
        blocks.append(_context("*მონახაზი:*"))
        for i in range(0, max(len(text), 1), CHUNK):
            blocks.append({"type": "section", "block_id": f"draft_{i // CHUNK}",
                           "text": {"type": "mrkdwn", "text": text[i:i + CHUNK]}})
        if len(text) > EDIT_LIMIT:
            blocks.append(_context("მონახაზი ძალიან გრძელია შესაცვლელად — მხოლოდ გაგზავნა ან გამოტოვება"))
        if draft.confidence == "unsure":
            blocks.append(_context("⚠️ ვერ გადავამოწმე ბოლომდე — გაგზავნამდე შეხედე"))
        if draft.sources:
            blocks.append(_context("წყარო: " + ", ".join(draft.sources)[:1900]))
    if error:
        blocks.append(_context(f"⚠️ {error}"))
    value = json.dumps(reply_to)
    elements = [_button("skip", "გამოტოვე", value)]
    if draft is not None:
        editable = [_button("edit", "შეცვალე", value)] if len(text) <= EDIT_LIMIT else []
        elements = [_button("send", "გაგზავნე", value, "primary")] + editable + elements
    blocks.append({"type": "actions", "block_id": "actions", "elements": elements})
    return blocks


def draft_text_from(blocks: list[dict]) -> str:
    parts = sorted((b for b in blocks if str(b.get("block_id", "")).startswith("draft_")),
                   key=lambda b: int(b["block_id"].split("_")[1]))
    return "".join(b["text"]["text"] for b in parts)


def outcome_blocks(blocks: list[dict], outcome: Literal["sent", "skipped", "answered"]) -> list[dict]:
    return [b for b in blocks if b.get("block_id") != "actions"] + [_context(OUTCOME_TEXT[outcome])]


def edit_modal(draft: str, private_metadata: str) -> dict:
    return {
        "type": "modal", "callback_id": "edit_draft", "private_metadata": private_metadata,
        "title": {"type": "plain_text", "text": "მონახაზის შეცვლა"},
        "submit": {"type": "plain_text", "text": "გაგზავნე"},
        "close": {"type": "plain_text", "text": "გაუქმება"},
        "blocks": [{"type": "input", "block_id": "draft", "label": {"type": "plain_text", "text": "ტექსტი"},
                    "element": {"type": "plain_text_input", "action_id": "text", "multiline": True,
                                "initial_value": draft}}],
    }
