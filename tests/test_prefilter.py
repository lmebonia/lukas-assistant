from pathlib import Path

import pytest

from assistant.config import load_config
from assistant.models import Msg
from assistant.prefilter import classify

CFG = load_config(Path(__file__).resolve().parent.parent / "config.toml")
LUKA, BOT, DM = CFG.luka_id, CFG.bot_user_id, CFG.bot_dm


def msg(**kw):
    base = dict(channel="C1", ts="1.0", thread_ts=None, user="U_OTHER", text="hi")
    base.update(kw)
    return Msg(**base)


@pytest.mark.parametrize("kw", [
    dict(is_bot=True),
    dict(user=BOT),
    dict(subtype="message_changed"),
    dict(subtype="message_deleted"),
    dict(subtype="channel_join"),
    dict(subtype="channel_leave"),
    dict(subtype="bot_message"),
    dict(text="   "),
])
def test_ignored(kw):
    assert classify(msg(**kw), CFG) == "ignore"


def test_edit_subtype_ignored():
    assert classify(msg(subtype="message_changed", user=LUKA), CFG) == "ignore"


def test_luka_in_bot_dm_is_command():
    assert classify(msg(channel=DM, user=LUKA, channel_type="im"), CFG) == "command"


def test_other_user_dm_to_bot_is_ignored():
    assert classify(msg(channel="D_OTHER", user="U_NINO", channel_type="im"), CFG) == "ignore"
    assert classify(msg(channel=DM, user="U_NINO", channel_type="im"), CFG) == "ignore"


def test_other_user_in_group_dm_is_candidate():
    assert classify(msg(channel="G1", user="U_NINO", channel_type="mpim"), CFG) == "candidate"


def test_luka_elsewhere():
    assert classify(msg(user=LUKA), CFG) == "luka"


def test_other_user_candidate():
    assert classify(msg(), CFG) == "candidate"
