"""Virtual batches only. These tests never import a launcher."""

import json
import os
from concurrent.futures import ThreadPoolExecutor

import pytest


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r22_journal import Journal

    def check(rows):
        if rows[0] != {"plan": "a" * 40}:
            raise ValueError("foreign")
        open_slot = None
        used = set()
        for r in rows[1:]:
            if r["event"] == "BEGIN":
                if open_slot or r["stage"] in used:
                    raise ValueError("occupied")
                open_slot = r["stage"]
                used.add(open_slot)
            elif r["event"] == "END":
                open_slot = None
            else:
                used.update(["N1", "I1"])
        return open_slot

    p = tmp_path / "log"
    p.write_text(json.dumps({"plan": "a" * 40}) + "\n")
    (tmp_path / "proof").write_bytes(b"local")
    return Journal(p, check)


def start(journal, slot="N1"):
    return journal.append({"event": "BEGIN", "stage": slot}, ["proof"])


def test_power_loss(ledger):
    from r22_journal import Journal

    start(ledger)
    new = Journal(ledger.path, ledger.check)
    assert new.read()[1] == "N1"
    with pytest.raises(ValueError):
        start(new)
    assert len(new.read()[0]) == 2


def test_torn_tail(ledger):
    start(ledger)
    with ledger.path.open("ab") as out:
        out.write(b'{"event":"END"')
        out.flush()
        os.fsync(out)
    before = ledger.path.read_bytes()
    with pytest.raises(ValueError):
        start(ledger, "I1")
    assert ledger.path.read_bytes() == before
    assert any(p.read_bytes() == before for p in ledger.path.parent.glob("torn.*"))


def test_corrupt_evidence(ledger):
    start(ledger)
    (ledger.path.parent / "proof").write_bytes(b"changed")
    with pytest.raises(ValueError):
        ledger.read()


def test_foreign(ledger):
    ledger.path.write_text('{"plan":"external"}\n')
    with pytest.raises(ValueError):
        start(ledger)


def test_competing_reservations(ledger):
    def reserve(_):
        try:
            start(ledger)
            return 1
        except ValueError:
            return 0

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(reserve, range(24))) == 1
    assert len(ledger.read()[0]) == 2


def test_no_reentry(ledger):
    start(ledger)
    for k in ["TRIP", "END"]:
        ledger.append({"event": k, "stage": "N1"}, ["proof"])
    with pytest.raises(ValueError):
        start(ledger, "I1")
    assert len(ledger.read()[0]) == 4


def test_truncated_complete_tail(ledger):
    before = ledger.path.read_bytes()
    start(ledger)
    ledger.path.write_bytes(before)
    with pytest.raises(ValueError):
        start(ledger)
