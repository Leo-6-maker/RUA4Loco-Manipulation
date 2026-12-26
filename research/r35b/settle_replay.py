"""Read-only applicability test of B1 receipt checks on legacy G2 records.

Does not enrol any task, create an authority or retrofit unrecorded run IDs.
Run as a module with the original v2 folder as sole argument.
"""

import csv
import json
import sys
from pathlib import Path
from types import SimpleNamespace

from rua.harness.mobile import MobileRequest

from . import judge
from .settle import COMMAND, FEED, ORIGIN, chain, checksum, classify, match_rows, require

ROOT = Path(__file__).resolve().parents[2] / "reports/r35b"


def public_cells():
    with (ROOT / "episodes.csv").open() as f:
        return [r for r in csv.DictReader(f) if r["transport"] != "reference"]


def load(root, row):
    rid = row["run_id"]
    p = root / rid
    require(checksum(p / "hashes.json") == row["evidence_sha256"], "seal")
    for name, h in json.loads((p / "hashes.json").read_text()).items():
        require(Path(name).name == name and checksum(p / name) == h, "source")
    data = json.loads((p / "result.json").read_bytes())
    require(data["run_id"] == rid and data["exit_code"] == 0, "exit")
    receipts = data["ledger"]
    xr = data["xr"]
    bind = dict(
        task_id=rid,
        run_id=rid,
        session_id=rid,
        transport_id=xr.get("session", rid),
        transport=row["transport"],
        owner=receipts[0]["owner"],
    )
    sess = SimpleNamespace(
        journal=SimpleNamespace(entries=lambda: receipts, session=rid),
        host=SimpleNamespace(evidence=xr) if xr else None,
        revocation=data["revocation"],
        sent={int(k): v for k, v in data["sent"].items()},
        rows=[(r[:-1], r[-1]) for r in FEED.iter_unpack((p / "feed.bin").read_bytes())],
    )
    packets = COMMAND.iter_unpack((p / "policy.bin").read_bytes())
    with (p / "decisions.csv").open() as f:
        sess.decisions = [
            (int(d["tick"]), int(d["arrival_ns"]), int(d["decision_ns"]), d["phase"], packet)
            for d, packet in zip(csv.DictReader(f), packets, strict=True)
        ]
    ctrl = data["agent"]
    t = SimpleNamespace(
        request=MobileRequest(rid),
        airborne=any(r[36] == 3 and r[32] >= 0.58 and not r[37] for r, _ in sess.rows),
        policy=SimpleNamespace(summary=lambda: ctrl),
        query=lambda: SimpleNamespace(claim_tick=data["task"]["claim_tick"]),
        _observed_claim=next((tick for tick, phase in ctrl["trace"] if phase == "DONE"), None),
        released=any(d[-1][0] == 4 for d in sess.decisions),
        stop_stage="release" if sess.revocation else "",
    )
    return p, t, sess, bind


def replay(root, row):
    p, t, s, b = load(root, row)
    phys = judge.score(p, t.request.goal_xy)
    require(
        phys["origin_step"] == ORIGIN
        and phys["clean_end"]
        and phys["safe"]
        and phys["control_ok"]
        and not phys["post_cutoff_actions"],
        "physical prerequisites",
    )
    states, _, events = judge._records(p)
    frames = match_rows(states, s.rows, ORIGIN)
    try:
        proof = chain(s, b, phys, events, frames)
    except ValueError as exc:
        if not str(exc).startswith("explicit_rejection:"):
            raise
        return "unknown", str(exc)
    require(len(proof) == 64, "missing proof")
    return classify(t, phys, states, frames)


if __name__ == "__main__":
    for row in public_cells():
        status, reason = replay(Path(sys.argv[1]), row)
        print(row["run_id"], status, reason)
        require(status == row["status"], "G2 incompatibility")
