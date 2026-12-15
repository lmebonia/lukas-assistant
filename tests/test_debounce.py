from assistant.debounce import Debouncer
from assistant.models import Msg


def m(ch, ts):
    return Msg(channel=ch, ts=ts, thread_ts=None, user="U1", text="x")


def collector():
    out = []
    return out, lambda ch, msgs: out.append((ch, [x.ts for x in msgs]))


def test_flushes_after_quiet():
    out, cb = collector()
    d = Debouncer(90, cb)
    for t in (0, 10, 20):
        d.add(m("C1", f"{t}.0"), now=t)
    d.tick(100)
    assert out == []
    d.tick(110)
    assert out == [("C1", ["0.0", "10.0", "20.0"])]
    d.tick(500)
    assert len(out) == 1


def test_conversations_independent():
    out, cb = collector()
    d = Debouncer(90, cb)
    d.add(m("C1", "1.0"), now=0)
    d.add(m("C2", "2.0"), now=50)
    d.tick(95)
    assert out == [("C1", ["1.0"])]
    d.tick(140)
    assert out[1] == ("C2", ["2.0"])


def test_burst_capped_to_newest_30():
    out, cb = collector()
    d = Debouncer(90, cb)
    for i in range(40):
        d.add(m("C1", f"{i}.0"), now=0)
    d.tick(90)
    assert out[0][1] == [f"{i}.0" for i in range(10, 40)]
