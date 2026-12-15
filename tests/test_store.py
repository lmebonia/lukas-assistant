import sqlite3
from datetime import date

from assistant.store import Store


def test_last_ts_moves_forward_only(tmp_path):
    s = Store(tmp_path / "s.sqlite")
    assert s.last_ts("C1") is None
    s.set_last_ts("C1", "100.1")
    s.set_last_ts("C1", "99.9")
    assert s.last_ts("C1") == "100.1"
    s.set_last_ts("C1", "100.2")
    assert s.last_ts("C1") == "100.2"


def test_daily_count_per_day(tmp_path):
    s = Store(tmp_path / "s.sqlite")
    d1, d2 = date(2026, 12, 15), date(2026, 12, 16)
    s.count_draft(d1)
    s.count_draft(d1)
    s.count_draft(d2)
    assert s.drafts_on(d1) == 2
    assert s.drafts_on(d2) == 1
    assert s.drafts_on(date(2026, 12, 17)) == 0


def test_pending_by_thread_and_conversation(tmp_path):
    s = Store(tmp_path / "s.sqlite")
    s.add_pending("n1", "C1", "t1")
    s.add_pending("n2", "C1", "t2")
    s.add_pending("n3", "C2", "t1")
    assert s.pending_for("C1", "t1") == ["n1"]
    assert sorted(s.pending_for("C1", None)) == ["n1", "n2"]
    s.close_pending("n1")
    assert s.pending_for("C1", "t1") == []
    assert s.pending_for("C1", None) == ["n2"]


def test_schema_has_no_text_columns(tmp_path):
    path = tmp_path / "s.sqlite"
    Store(path)
    con = sqlite3.connect(path)
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    cols = [c[1] for t in tables for c in con.execute(f"PRAGMA table_info({t})")]
    assert cols
    assert not [c for c in cols if any(w in c.lower() for w in ("text", "body", "draft"))]


def test_claim_pending_only_once(tmp_path):
    s = Store(tmp_path / "s.sqlite")
    s.add_pending("n1", "C1", "t1")
    assert s.claim_pending("n1") is True
    assert s.claim_pending("n1") is False
    s.reopen_pending("n1")
    assert s.claim_pending("n1") is True
    assert s.claim_pending("unknown") is False
