"""Clock, ownership and ordering cases for the unchanged observer callback."""

import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def feed(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    return importlib.import_module("r17_feed")


def test_writer_metadata(feed):
    msg = SimpleNamespace()
    info = dict(publication_sequence_number=3, source_timestamp=110, received_timestamp=118)
    r = feed.provenance(msg, info, 130, 131, "10")
    assert r["header"] is None and r["dds"] == 110
    with pytest.raises(RuntimeError):
        feed.provenance(msg, dict(info, publication_sequence_number=0), 130, 131, "10")
    with pytest.raises(RuntimeError):
        feed.provenance(msg, dict(info, received_timestamp=109), 130, 131, "10")


def test_late_commit_cannot_clear(feed, monkeypatch):
    t = [200000000]
    monkeypatch.setattr(feed, "clock", lambda: t[0])
    monkeypatch.setattr(feed, "wall", lambda: t[0])
    sent = []
    g = feed.Guard("e", lambda: sent.append(2), lambda: True)
    g.thread.start = lambda: None
    g.thread.join = lambda: None

    def put(k, n):
        g.commit(k, dict(header=None, lo=t[0], wall=t[0], dds=t[0], seq=n, gid=k))

    for k in ["ac", "bc"]:
        put(k, 1)
    g.arm(dict(ac="ac", bc="bc"))
    t[0] += 100000000
    assert g.read("GUARD")
    t[0] += 1
    with pytest.raises(RuntimeError):
        put("ac", 2)
    assert not g.read("GUARD") and sent == [2]
    assert not g.end()


def test_no_replacement(feed):
    g = feed.Guard("x", lambda: None, lambda: True)
    r = dict(seq=1, lo=1, wall=1, header=None, dds=1, gid="1")
    g.commit("bc", r)
    for new in [r, dict(r, seq=2, dds=2, gid="2")]:
        with pytest.raises(RuntimeError):
            g.commit("bc", new)
