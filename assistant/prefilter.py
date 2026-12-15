from typing import Literal

from assistant.config import Config
from assistant.models import Msg

IGNORED_SUBTYPES = {"message_changed", "message_deleted", "channel_join", "channel_leave", "bot_message"}


def classify(msg: Msg, cfg: Config) -> Literal["ignore", "luka", "candidate", "command"]:
    if msg.is_bot or msg.user == cfg.bot_user_id or msg.subtype in IGNORED_SUBTYPES or not msg.text.strip():
        return "ignore"
    if msg.user == cfg.luka_id:
        return "command" if msg.channel == cfg.bot_dm else "luka"
    if msg.channel_type == "im" or msg.channel == cfg.bot_dm:
        return "ignore"
    return "candidate"
