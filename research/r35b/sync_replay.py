"""Read-only CPU policy replay. No socket, model, launcher or settlement.

RUA_B1_ARCHIVE=/path/to/archive .venv/bin/python -B -m research.r35b.sync_replay
"""

import csv
import hashlib
import json
import os
import struct
import sys
from itertools import zip_longest
from pathlib import Path

from research.r35b.run import SRC, provider
from rua.harness.mobile import MobileRequest
from rua.harness.runtime import Runtime

ROOT = SRC.parents[1]
EVIDENCE = ROOT / "reports/r35b/evidence.csv"
FEED = struct.Struct("<52dQ")
CMD = struct.Struct("<12d")
NAMES = ("sync_F1_reference", "sync_F2_reference", "sync_F8_reference")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, label):
    if not ok:
        raise ValueError(label)


class FeedOnly:
    """The policy only sees one 52-double frame per observe/propose handshake."""

    async_rt = False
    scheduler = "R0"

    def __init__(self, raw):
        require(raw and len(raw) % FEED.size == 0, "missing or partial feed")
        self.frames = FEED.iter_unpack(raw)
        self.rows = []
        self.current = None
        self.bound = False

    def bind(self, task_id):
        require(not self.bound, "reused replay")
        self.bound = True

    def observe(self):
        require(self.bound and self.current is None, "missing proposal")
        row = next(self.frames, None)
        if row is None:
            raise EOFError
        require(row[0] == len(self.rows), "feed gap")
        self.current = row[:52]
        return self.current

    def propose(self, frame, packet, phase):
        require(frame is self.current and not packet[8], "mismatched frame or credential")
        self.rows.append((int(frame[0]), phase, CMD.pack(*packet)))
        self.current = None


def replay(raw):
    session = FeedOnly(raw)
    sys.path.insert(0, str(SRC))
    try:
        task = Runtime.mobile(MobileRequest("cpu-only"), session, provider)
        require(
            all(
                Path(sys.modules[name].__file__).resolve() == SRC / f"{name}.py"
                for name in ("policies34", "common34")
            ),
            "foreign policy",
        )
        terminal = task.run()
    finally:
        sys.path.pop(0)
    require(
        task.reconcile() == terminal
        and not terminal.verified
        and terminal.effect_verified is None
        and terminal.status == "unknown"
        and terminal.reason == "eof_pending_evidence",
        "unsupported terminal evidence",
    )
    require(len(session.rows) * FEED.size == len(raw), "short replay")
    return session.rows, task.policy.summary(), terminal


def compare(expected, actual):
    first = None
    n = 0
    for tick, (left, right) in enumerate(zip_longest(expected, actual)):
        if left == right:
            continue
        n += 1
        if first is None:
            field = "length"
            if left is not None and right is not None:
                if left[0] != right[0]:
                    field = "tick"
                elif left[1] != right[1]:
                    field = "phase"
                else:
                    col = next(
                        j
                        for j in range(12)
                        if left[2][8 * j : 8 * j + 8] != right[2][8 * j : 8 * j + 8]
                    )
                    field = f"packet[{col}]"
            first = {"tick": tick, "field": field}
    return dict(first=first, different_frames=n)


def reference(folder, hashes, output):
    rows, agent, terminal = output
    raw = (folder / "policy.bin").read_bytes()
    require(len(raw) % CMD.size == 0, "short command")
    for name in ("policy.bin", "decisions.csv", "result.json"):
        require(sha((folder / name).read_bytes()) == hashes[name], "changed " + name)
    with (folder / "decisions.csv").open() as f:
        decisions = list(csv.DictReader(f))
    expected = [
        (int(d["tick"]), d["phase"], raw[i * CMD.size : (i + 1) * CMD.size])
        for i, d in enumerate(decisions)
    ]
    require(len(expected) * CMD.size == len(raw), "proposal/phase coverage")
    archived = json.loads((folder / "result.json").read_bytes())["agent"]
    keys = (
        "claimed_success",
        "done_tick",
        "aborted",
        "abort_reason",
        "final_phase",
        "safety_stopped",
    )
    decision = {k: agent[k] for k in keys}
    claim = archived["done_tick"] if archived["claimed_success"] else None
    match = decision == {k: archived[k] for k in keys} and terminal.claim_tick == claim

    def canonical(value):
        return sha(
            json.dumps(
                value,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
                default=lambda v: v.item(),
            ).encode()
        )

    summaries_match = canonical(agent) == canonical(archived)
    reconstructed = sha(b"".join(r[2] for r in rows))
    diff = compare(expected, rows)
    return dict(
        run_id=folder.name,
        frames=len(rows),
        proposals=sum(CMD.unpack(r[2])[0] != 0 for r in rows),
        feed_sha256=hashes["feed.bin"],
        archived_policy_sha256=hashes["policy.bin"],
        replay_policy_sha256=reconstructed,
        decisions_sha256=hashes["decisions.csv"],
        replay_status=terminal.status,
        claim_tick=terminal.claim_tick,
        policy=decision,
        claim_match=match,
        archived_agent_sha256=canonical(archived),
        replay_agent_sha256=canonical(agent),
        archived_phase_sha256=canonical([r[:2] for r in expected]),
        replay_phase_sha256=canonical([r[:2] for r in rows]),
        matched=match
        and summaries_match
        and not diff["different_frames"]
        and reconstructed == hashes["policy.bin"],
        **diff,
    )


def run(root):
    require(
        sha(EVIDENCE.read_bytes())
        == "a24027293055eba1d9b615ee7661ff42fe260bc3c77f3d7bfbdc476a1439650c",
        "G2 seal list",
    )
    with EVIDENCE.open() as f:
        pins = {r["run_id"]: r for r in csv.DictReader(f)}
    sources = {
        p.name: sha(p.read_bytes())
        for p in (
            SRC / "policies34.py",
            SRC / "common34.py",
            ROOT / "research/r35b/run.py",
            ROOT / "src/rua/harness/mobile.py",
            ROOT / "src/rua/harness/runtime.py",
            Path(__file__),
        )
    }
    for line in (ROOT / "research/r35b/inputs.sha256").read_text().splitlines():
        h, p = line.split()
        if Path(p).name in sources:
            require(sources[Path(p).name] == h, "changed provider")
    outputs = {}
    for name in NAMES:
        raw = (root / name / "feed.bin").read_bytes()
        require(sha(raw) == pins[name]["feed.bin"], "wrong feed")
        outputs[name] = replay(raw)
    # All three public Runtime tasks have stopped before any reference decisions are read.
    cases = [reference(root / n, pins[n], outputs[n]) for n in NAMES]
    return dict(
        kind="CPU observation replay only",
        scheduler="R0",
        starts=0,
        writes=0,
        baseline="3e1ef948f1b02eaeb658642f348551ee163fccc4",
        sources=sources,
        cases=cases,
        matched=all(c["matched"] for c in cases),
    )


if __name__ == "__main__":
    result = run(Path(os.environ["RUA_B1_ARCHIVE"]))
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(0 if result["matched"] else 1)
