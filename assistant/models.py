from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class Msg:
    channel: str
    ts: str
    thread_ts: str | None
    user: str
    text: str
    is_bot: bool = False
    subtype: str | None = None
    channel_type: str = "channel"


@dataclass(frozen=True)
class TriageResult:
    relevant: bool
    reason: str
    trigger_ts: str | None


@dataclass(frozen=True)
class Draft:
    text: str
    confidence: Literal["checked", "unsure"]
    sources: list[str] = field(default_factory=list)
