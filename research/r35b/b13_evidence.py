"""Read-only reconstruction of the public runtime from origin-bound files."""

import struct
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

from rua.harness.mobile import MobileRequest
from rua.harness.receipts import Journal

from . import judge, settle
from .b2.intake import GOAL, digest, load, require, same
from .b13_gates import FIELDS, verify_gates
from .b13_policy import replay_stored
from .b13_terminal import read_terminal

FIELDS_JOURNAL = "session request owner epoch op digest tick pending_ns terminal_ns state".split()


def _ids(obj):
    require(all(str(int(k)) == str(k) for k in obj), "invalid command key")
    return {int(k): v for k, v in obj.items()}


def restore(folder, data):
    raw = load(folder / "gate_evidence.json")
    require(set(raw) == set(FIELDS), "unexpected gate fields")
    s = SimpleNamespace(**raw)
    s.checks = _ids(s.checks)
    s.rows = [(r[:-1], r[-1]) for r in judge._rows(folder, "feed.bin", settle.FEED)]
    s.sent = _ids(data["sent"])
    s.withdrawn = _ids(data["withdrawn"])
    s.revocation = data["revocation"]
    s.host = SimpleNamespace(evidence=data["xr"]) if data["xr"] else None
    ledger = [{k: v[k] for k in FIELDS_JOURNAL} for v in data["ledger"]]
    s.journal = SimpleNamespace(session=s.session_id, entries=lambda: ledger)
    meta = judge._read_csv(folder, "decisions.csv", ("tick", "arrival_ns", "decision_ns", "phase"))
    packets = judge._rows(folder, "policy.bin", settle.COMMAND)
    s.decisions = [
        (int(d["tick"]), int(d["arrival_ns"]), int(d["decision_ns"]), d["phase"], p)
        for d, p in zip(meta, packets, strict=True)
    ]
    require(
        len(s.rows) == data["feed"] and len(s.decisions) == data["decisions"], "timeline lengths"
    )
    return s


def verify_seal(folder):
    require(folder.resolve() == folder and not folder.is_symlink(), "invalid directory")
    seal = load(folder / "hashes.json")
    require(
        {
            "events.csv",
            "markers.csv",
            "states.bin",
            "ticks.bin",
            "feed.bin",
            "decisions.csv",
            "policy.bin",
            "inputs.json",
            "result.json",
            "disturbances.txt",
            "binding.json",
            "start.json",
            "settlement.json",
            "terminal.intent",
            "gate_evidence.json",
            "receipts.sqlite",
        }
        <= seal.keys(),
        "incomplete public archive",
    )
    for name, expected in seal.items():
        require(
            name and "/" not in name and "\\" not in name and digest(folder / name) == expected,
            "bad sealed source " + name,
        )


def verify_public(folder, data, physical, cell):
    """Reconstruct identity, visibility, votes, policy, receipts and termination.

    An explicit rejection retains an unknown task even if both windows passed.
    Unknown transports can only be inspected with restore(), never upgraded.
    """
    verify_seal(folder)
    require(
        same(load(folder / "result.json"), data) and same(physical, data["score"]),
        "score or record mismatch",
    )
    s = restore(folder, data)
    run = cell["run_id"]
    req = MobileRequest(run)
    b = load(folder / "binding.json")
    final = load(folder / "settlement.json")
    start = load(folder / "start.json")
    logged = data["task"]
    route = cell["transport"]
    require(
        same(final["binding"], b)
        and start["run_id"] == run
        and start["pid"] == b["pid"]
        and same(final["forensic"]["online"], data["online"])
        and final["task_id"]
        == logged["task_id"]
        == b["run_id"]
        == b["task_id"]
        == s.task_id
        == run
        == folder.name
        == data["run_id"]
        and s.session_id == b["session_id"]
        and b["session_id"]
        and logged == asdict(read_terminal(folder, run, s.session_id))
        and all(final[k] == v for k, v in logged.items())
        and b["protocol"] == "B1.3-v1/R34"
        and b["origin_step"] == physical["origin_step"] == settle.ORIGIN
        and b["goal_sha256"] == physical["goal_sha256"] == settle.digest(struct.pack("<2d", *GOAL))
        and b["request_sha256"] == settle.digest(settle.canonical(asdict(req)))
        and b["policy"] == "H1+G1"
        and b["policy_sha256"] == settle.POLICY
        and b["common_sha256"] == settle.COMMON
        and b["plant_sha256"] == settle.PLANT
        and b["judge_sha256"] == digest(Path(judge.__file__))
        and b["transport"] == route
        and bool(data["xr"]) == (route == "xr")
        and b["owner"] == s.initial_owner == (data["xr"]["owners"][0] if s.host else "direct")
        and b["transport_id"] == (data["xr"]["session"] if s.host else s.session_id)
        and b["scheduler"] == s.scheduler == cell.get("scheduler", "R0")
        and b["async_rt"] is s.async_rt is ("pair_id" in cell)
        and b["delay_ms"] == s.delay_ms == cell.get("delay_ms", 0)
        and final["exit_code"] == data["exit_code"] == 0
        and final["forensic"]["eof"] is True
        and s.terminal_cause == "EOFError"
        and s.terminal_ns is not None
        and not data["errors"]
        and not data["extra"]
        and data["started"] is True,
        "public identity",
    )
    sources = {n: digest(folder / n) for n in (*settle.RAW, "binding.json")}
    sources.update(
        feed=digest(folder / "feed.bin"), decisions=settle.digest(settle.canonical(s.decisions))
    )
    require(
        same(final["sources"], sources)
        and _ids(final["admission"]) == s.checks
        and _ids(final["withdrawals"]) == s.withdrawn,
        "source mismatch",
    )
    # Independently join the durable SQLite journal. An updated JSON seal
    # must not turn cross-run or fabricated receipts into local evidence.
    import sqlite3
    from contextlib import closing

    conn = (folder / "receipts.sqlite").as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(conn, uri=True)) as db:
        db.row_factory = sqlite3.Row
        durable = [dict(r) for r in db.execute("SELECT * FROM journal ORDER BY rowid")]
    require(same(durable, s.journal.entries()), "journal mismatch")
    joined, extra = Journal.reconcile(s.journal, physical["applications"])
    require(not extra and same(data["ledger"], joined), "event disposition mismatch")
    gates = verify_gates(s)
    p = replay_stored(req, s, data["agent"])
    require(
        same(final["runtime"], dict(policy=p, gates=gates))
        and p["initial_sha256"] == b["initial_sha256"]
        and p["claim_tick"] == logged["claim_tick"],
        "replay mismatch",
    )
    states, _, events = judge._records(folder)
    frames = settle.match_rows(states, s.rows, settle.ORIGIN)
    trace = dict(
        ledger=s.journal.entries(),
        sent=s.sent,
        withdrawn=s.withdrawn,
        xr=data["xr"],
        revocation=s.revocation,
        applications=physical["applications"],
    )
    require(
        final["forensic"]["sha256"] == settle.digest(settle.canonical(trace)), "forensic mismatch"
    )
    try:
        receipts = settle.chain(s, b, physical, events, frames)
    except ValueError as exc:
        if not str(exc).startswith("explicit_rejection:"):
            raise
        require(
            logged["status"] == "unknown"
            and logged["reason"] == str(exc)
            and final["receipt_digest"] is None
            and not data["receipts_ok"],
            "rejection upgraded",
        )
    else:
        require(
            receipts == final["receipt_digest"] and data["receipts_ok"] is True, "receipt mismatch"
        )
        # Do not trust agreement among three copied status fields. The
        # independently derived status must also be reproducible.
        selected = {(t, a) for t, a, _ in s.observed}
        replay_task = SimpleNamespace(
            request=req,
            policy=SimpleNamespace(summary=lambda: data["agent"]),
            query=lambda: SimpleNamespace(claim_tick=p["claim_tick"]),
            _observed_claim=p["claim_tick"],
            airborne=any(
                r[36] == 3 and r[37] == 0 and r[32] >= 0.58
                for r, a in s.rows
                if (int(r[0]), a) in selected
            ),
            released=any(d[-1][0] == 4 and int(d[-1][1]) in s.sent for d in s.decisions),
            stop_stage="release" if s.revocation else "",
        )
        require(
            physical["safe"]
            and physical["clean_end"]
            and physical["control_ok"]
            and not physical["safety_stop"]
            and not physical["post_cutoff_actions"],
            "physical prerequisite",
        )
        status, why = settle.classify(replay_task, physical, states, frames)
        require(
            (status, why) == (logged["status"], logged["reason"])
            and logged["effect_verified"]
            is (True if status == "verified" else False if status == "failed" else None),
            "false terminal",
        )
    return s, final
