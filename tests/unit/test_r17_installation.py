from rua.harness.continuous import Request, Transaction
from rua.harness.installation import Installation


def channel():
    t = Transaction(Request("session", "epoch", 1, "A", "state", 1, 100, b"one"))
    return Installation(t, "boot", "mode", 200, 14)


def active():
    c = channel()
    assert send(c, 2)
    assert c.ticket.receipt(3, "epoch", c.ticket.request.key)
    assert c.window(4, "boot", "mode", 1, "full", 14)
    return c


def send(c, t, ready=True):
    return c.send(t, "boot", "mode", "A", ready, True, lambda data: None)


def test_absent_reset_and_cancel_priority():
    c = channel()
    assert not send(c, 2, False) and not send(c, 3)
    d = channel()
    d.cancel(2)
    assert not send(d, 2)
    assert not d.outcome()["allow_next"]


def test_duplicate_unknown_and_delayed_reply():
    c = channel()
    assert send(c, 2) and not send(c, 3)
    assert not c.ticket.receipt(100, "epoch", c.ticket.request.key)
    assert c.outcome()["installation"] == "UNKNOWN" and not c.outcome()["retry"]
    c = active()
    c.cancel(5)
    assert not c.carried(6, "boot", "mode", 1, "full")


def test_identity_dimension_sequence():
    assert not active().carried(5, "prior", "mode", 1, "full")
    assert not active().carried(5, "boot", "mode", 1, "reset")
    assert not active().window(5, "boot", "new", 2, "next", 14)
    assert not active().window(5, "boot", "mode", 3, "next", 14)
    assert not active().window(5, "boot", "mode", 2, "next", 7)
    assert not active().window(5, "boot", "mode", 2, "full", 14)
    assert not active().window(200, "boot", "mode", 2, "other", 14)
    assert not active().carried(3, "boot", "mode", 1, "full")


def test_renew_and_invalidate():
    c = active()
    assert c.carried(5, "boot", "mode", 1, "full")
    assert c.window(6, "boot", "mode", 2, "next", 14)
    assert c.carried(7, "boot", "mode", 2, "next")
    assert c.outcome()["installation"] == "VERIFIED"
    assert not c.outcome()["allow_next"]
    c.cancel(8)
    assert not c.window(9, "boot", "mode", 3, "z", 14)
