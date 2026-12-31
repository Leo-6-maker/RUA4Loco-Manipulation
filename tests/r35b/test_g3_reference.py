"""CPU-only lockstep tests. Optional historical replay never opens a socket."""

import csv
import json
import struct
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

from research.r35b import b1_timing
from research.r35b.b2 import audit
from research.r35b.b2.intake import digest, load, require, same, sha
from research.r35b.g3 import reference as ref

TEST_KEY = 311123
WIRE = struct.Struct("<52d")


def sample(t):
    r = [0.0] * 52
    r[:6] = [t, 11.5 + t * 0.01, 11.5 + t * 0.01, t + 1, 2, 1]
    r[8:12] = [0.35, 0, 0.58, 1]
    r[15:22] = [0.023, 0, 0.31, 0, 0.6, 0.2, 0.2]
    r[24:26] = [0.044, 0.044]
    r[28], r[30:33], r[37], r[45], r[48] = 15, [0.435, 0, 0.522], 1, 55, 1
    return r


class Memory:
    def __init__(self, frames):
        self.frames = iter(frames)
        self.wire = []
        self.timeouts = []
        self.short = False

    def settimeout(self, t):
        self.timeouts.append(t)

    def recvmsg(self, n):
        assert n == WIRE.size
        r = next(self.frames, None)
        return (WIRE.pack(*r) if r is not None else b"", [], 0, None)

    def send(self, raw):
        assert len(raw) == ref.POLICY.size
        p = ref.POLICY.unpack(raw)
        assert p[8] == TEST_KEY
        self.wire.append(ref.POLICY.pack(*p[:8], 0, *p[9:]))
        return len(raw) - int(self.short)


def execute(path, mem):
    return ref.run(mem, TEST_KEY, ref.MobileRequest(path.name), path)


@pytest.mark.parametrize(
    "index,value,why",
    [
        (0, 1, "reference_frame"),
        (1, 11.4, "reference_frame"),
        (2, 11.6, "reference_frame"),
        (5, 2, "reference_frame"),
        (4, 3, "reference_frame"),
        (29, 1, "SafetyStop"),
        (28, 14, "stance"),
        (38, 1, "stance"),
        (43, 0.035, "stance"),
        (41, -0.08, "stance"),
        (48, 0.5, "invalid pose quaternion"),
    ],
)
def test_no_write_after_rejection(tmp_path, index, value, why):
    bad = sample(0)
    bad[index] = value
    mem = Memory([bad, sample(1)])
    s = execute(tmp_path, mem)
    assert not mem.wire and not s.sent and s.evidence["failure"] == why
    assert s.policy.safety_stopped == (index == 29)


def test_short_send_is_unknown_no_resend(tmp_path):
    mem = Memory([sample(0), sample(1)])
    mem.short = True
    s = execute(tmp_path, mem)
    assert len(mem.wire) == 1 and not s.sent and s.evidence["failure"] == "OSError"
    assert s.policy.phase == "INIT_CHECK_A"
    ledger, _ = ref.receipts(s, [])
    assert ledger[0]["state"] == "unknown" and not ledger[0]["received"]


def test_wall_stall_before_write(tmp_path):
    mem = Memory([sample(0)])
    with patch.object(ref, "monotonic_ns", side_effect=[1, 2, 8_000_000_002, 8_000_000_003]):
        s = execute(tmp_path, mem)
    assert not mem.wire and s.evidence["failure"] == "feedback_stalled"
    assert s.withdrawn[1001]["reason"] == "feedback_stalled"
    assert ref.receipts(s, [])[0][0]["state"] == "withdrawn"


def test_short_eof_never_credit(tmp_path):
    mem = Memory([sample(0), sample(1)])
    s = execute(tmp_path, mem)
    assert s.evidence["failure"] == "incomplete_feed"
    assert mem.timeouts == [60, 8] and len(mem.wire) == len(s.decisions) == 2
    assert ref.POLICY.unpack(mem.wire[0])[0] == 3
    assert ref.POLICY.unpack(mem.wire[1]) == ref.IDLE
    assert set(s.sent) == {1001} and not s.revocation and not s.withdrawn
    assert all(not d[-1][8] for d in s.decisions)


@pytest.mark.parametrize("first_settled,expected", [(4199, [4199]), (4200, []), (4201, [])])
def test_cutoff_never_creates_new_command(tmp_path, first_settled, expected):
    def frames():
        for i in range(4260):
            r = sample(i)
            if i < first_settled:
                r[45] = 0
            yield r

    mem = Memory(frames())
    s = execute(tmp_path, mem)
    assert not s.evidence["failure"] and len(mem.wire) == 4260
    assert [d[0] for d in s.decisions if d[-1][0]] == expected
    assert not s.policy.claimed_success


def test_identity_gate(tmp_path):
    with pytest.raises(ValueError, match="reference_binding"):
        ref.run(Memory([]), TEST_KEY, ref.MobileRequest("foreign"), tmp_path)


def test_cancel_not_blocked_by_stance_or_capture(tmp_path):
    row = sample(0)
    row[28], row[2] = 0, 10
    mem = Memory([row])
    p = (2.0, 1001.0, 1.0, *(0.0,) * 9)
    with patch.object(ref, "decision_step", return_value=(None, p)):
        s = execute(tmp_path, mem)
    assert list(s.sent) == [1001]
    app = dict(
        id=1001, event="cancel", tick=0, epoch=2, accepted=True, mono_ns=s.sent[1001]["send_ns"]
    )
    assert ref.receipts(s, [app])[0][0]["received"]
    assert not ref.receipts(s, [dict(app, epoch=1)])[0][0]["received"]
    with pytest.raises(ValueError, match="duplicate_application"):
        ref.receipts(s, [app, app])


@pytest.fixture(scope="module")
def archive(tmp_path_factory):
    """An immobile synthetic feed reaches refusal. It has no physical evidentiary value."""
    path = tmp_path_factory.mktemp("anonymous")

    def stream():
        epoch, released = 1, None
        for i in range(4260):
            row = sample(i)
            row[5] = epoch
            row[4] = 2 if released is None else 3
            yield row
            op = ref.POLICY.unpack(mem.wire[-1])[0]
            epoch += int(op in (2, 4))
            if op == 4:
                released = i
            if released is not None and i == released + 23:
                return

    mem = Memory(stream())
    s = execute(path, mem)
    assert not s.evidence["failure"] and s.policy.aborted
    with (path / "decisions.csv").open("x", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(("tick", "arrival_ns", "decision_ns", "phase"))
        writer.writerows(d[:4] for d in s.decisions)
    (path / "feed.bin").write_bytes(b"".join(ref.FEED.pack(*row, ns) for row, ns in s.rows))
    (path / "policy.bin").write_bytes(b"".join(mem.wire))
    apps = [
        dict(
            id=int(p[1]),
            event=ref.OPS[int(p[0])],
            tick=t,
            epoch=int(p[2]) + int(p[0] in (2, 4)),
            accepted=True,
            mono_ns=s.sent[int(p[1])]["end_ns"],
        )
        for t, _, _, _, p in s.decisions
        if p[0]
    ]
    ledger, extra = ref.receipts(s, apps)
    data = dict(
        run_id=path.name,
        reference=s.evidence,
        started=True,
        receipts_ok=True,
        exit_code=0,
        score=dict(applications=apps),
        agent=s.policy.summary(),
        feed=len(s.rows),
        decisions=len(s.decisions),
        sent=s.sent,
        ledger=ledger,
        extra=extra,
        xr={},
        withdrawn={},
        revocation={},
        errors=[],
    )
    return path, json.loads(json.dumps(data))


def test_rebuild(archive):
    path, data = archive
    report = ref.verify(path, data)
    assert report["replayed"] == data["feed"] and report["first_diff"] is None
    assert report["proposals"] == len(data["ledger"])


@pytest.mark.parametrize(
    "attack",
    [
        "identity",
        "owner",
        "cross_run",
        "epoch",
        "tick",
        "agent",
        "gate",
        "end",
        "extra",
        "commitment",
        "terminal",
        "stale",
        "phase",
        "policy",
        "coverage",
        "changed_initial",
    ],
)
def test_tamper(archive, tmp_path, attack):
    path, original = archive
    data = deepcopy(original)
    proof = data["reference"]
    if attack == "identity":
        data["run_id"] = "other"
    elif attack == "owner":
        data["ledger"][0]["owner"] = "direct"
    elif attack == "cross_run":
        proof["task_id"] = "other"
    elif attack == "epoch":
        data["score"]["applications"][-1]["epoch"] -= 1
    elif attack == "tick":
        data["sent"]["1001"]["latest_tick"] += 1
    elif attack == "agent":
        data["agent"]["claimed_success"] = True
    elif attack == "gate":
        proof["gate_ns"]["1001"] = 0
    elif attack == "end":
        data["sent"]["1001"]["end_ns"] = 1
    elif attack == "extra":
        data["extra"] = [99]
    elif attack == "commitment":
        proof["sent_sha256"] = "0" * 64
    elif attack == "terminal":
        proof["terminal_cause"] = "TimeoutError"
    elif attack == "coverage":
        del proof["gate_ns"]["1001"]
    elif attack == "changed_initial":
        proof["initial_sha256"] = "f" * 64
    else:
        copy = tmp_path / path.name
        copy.mkdir()
        for file in path.iterdir():
            (copy / file.name).write_bytes(file.read_bytes())
        path = copy
        if attack == "phase":
            f = path / "decisions.csv"
            f.write_bytes(f.read_bytes().replace(b"OPEN_GRIP", b"ABORTED", 1))
        else:
            f = path / ("policy.bin" if attack == "policy" else "feed.bin")
            field, value = (7, 0.04) if attack == "policy" else (2, 11.47)
            with f.open("r+b") as out:
                out.seek(field * 8)
                out.write(struct.pack("<d", value))
    with pytest.raises(ValueError):
        ref.verify(path, data)


def replay(folder, pin):
    """Re-evaluate only at recorded times. No simulated plant or time interpolation."""
    for filename in (
        "feed.bin",
        "policy.bin",
        "decisions.csv",
        "result.json",
        "states.bin",
        "ticks.bin",
        "events.csv",
        "markers.csv",
    ):
        require(digest(folder / filename) == pin[filename], "old commitment")
    data = load(folder / "result.json")
    feed = list(ref.FEED.iter_unpack((folder / "feed.bin").read_bytes()))
    meta = b1_timing.read(folder / "decisions.csv")
    by_tick = {a["latest_tick"]: a for a in data["sent"].values()}
    clocks = []
    for i, (row, d) in enumerate(zip(feed, meta, strict=True)):
        clocks.extend((row[-1], int(d["decision_ns"])))
        if i in by_tick:
            a = by_tick[i]
            # Old runs have no separate gate stamp. Evaluate at old send only.
            clocks.extend((a["send_ns"], a["send_ns"], a["end_ns"]))
    clocks.append(clocks[-1])
    mem = Memory(r[:-1] for r in feed)
    anonymous = Path(pin["feed.bin"][:24])
    with patch.object(ref, "monotonic_ns", side_effect=clocks):
        s = execute(anonymous, mem)
    require(not s.evidence["failure"], "reference stopped: " + s.evidence["failure"])
    require(sha(b"".join(mem.wire)) == pin["policy.bin"], "policy mismatch")
    require(s.evidence["feed_sha256"] == pin["feed.bin"], "observation mismatch")
    require(same(s.sent, data["sent"]), "send mismatch")
    require(
        same(ref.receipts(s, data["score"]["applications"]), (data["ledger"], [])),
        "receipt mismatch",
    )
    require(same(s.policy.summary(), data["agent"]), "summary mismatch")
    require(
        all(
            (int(d["tick"]), int(d["arrival_ns"]), int(d["decision_ns"]), d["phase"]) == x[:4]
            for d, x in zip(meta, s.decisions, strict=True)
        ),
        "decision mismatch",
    )
    req = ref.MobileRequest(anonymous.name)
    report = ref._audit_trace(req, s, data["agent"], s.evidence)
    # Physical evidence enters *only* after the memory loop is closed.
    score = ref.judge.score(folder, req.goal_xy)
    require(same(score, data["score"]), "historical score changed")
    states = ref.judge._rows(folder, "states.bin", ref.judge.STATE)
    timeline = audit.command_evidence(folder, data, score, "reference", folder.name, states)
    late = [
        item["cid"] for item in timeline if any(v for k, v in item.items() if k.endswith("_late"))
    ]
    return dict(
        source=folder.name,
        feed_sha256=pin["feed.bin"],
        decisions_sha256=pin["decisions.csv"],
        result_sha256=pin["result.json"],
        matched_legacy_receipts=len(data["ledger"]),
        historical_commands_sha256=audit.canonical(timeline),
        historical_applications=Counter(a["level"] for a in timeline),
        historical_late_ids=late,
        cutoff_frame_present=len(feed) > 4200,
        active_at_or_after_cutoff=sum(bool(d[-1][0]) for d in s.decisions[4200:]),
        **report,
    )


if __name__ == "__main__":
    rows = [
        replay(Path(sys.argv[1]) / name, pin)
        for name, pin in b1_timing.pins().items()
        if name.startswith("sync_") and name.endswith("_reference")
    ]
    require(len(rows) == 3, "reference selection")
    print(
        json.dumps(
            dict(
                kind="CPU-only historical observation replay to memory",
                physical_starts=0,
                historical_gate_ns=None,
                historical_terminal_ns=None,
                vote_evaluation="at archived send_ns",
                g2=b1_timing.BASE,
                commitments=b1_timing.EVIDENCE,
                runs=rows,
            ),
            indent=2,
        )
    )
