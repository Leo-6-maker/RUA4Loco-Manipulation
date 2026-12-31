"""Single cold-cell lifecycle. Shared by both reviewed execution matrices.

Only the isolated child coordinator can reach the plant path. No fallback to
the historical launcher, no additional producer and no write on reconciliation.
"""

import csv
import json
import os
import secrets
import socket
import subprocess
import time
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path

from rua.backends.system0 import System0Session
from rua.harness.mobile import MobileRequest
from rua.harness.runtime import Runtime

from . import island13, judge, settle
from .b2.intake import digest, require
from .b2.provider import provider
from .b13_gates import gate_evidence
from .b13_terminal import read_terminal
from .xr import XRHost


def store(path, value):
    with path.open("x", encoding="utf8") as f:
        json.dump(value, f, indent=2, allow_nan=False, default=lambda x: x.item())
        f.write("\n")


def seal(folder):
    records = {
        p.name: digest(p)
        for p in sorted(folder.iterdir())
        if p.is_file() and p.name != "hashes.json"
    }
    store(folder / "hashes.json", records)
    return digest(folder / "hashes.json")


def save_frames(folder, s):
    with (folder / "feed.bin").open("xb") as f:
        for row, ns in s.rows:
            f.write(settle.FEED.pack(*row, ns))
    with (
        (folder / "policy.bin").open("xb") as f,
        (folder / "decisions.csv").open("x", newline="") as d,
    ):
        w = csv.writer(d, lineterminator="\n")
        w.writerow(["tick", "arrival_ns", "decision_ns", "phase"])
        for tick, arrival, ns, phase, p in s.decisions:
            require(not p[8], "credential in evidence")
            w.writerow([tick, arrival, ns, phase])
            f.write(settle.COMMAND.pack(*p))


def collect(folder, s, reference, supervisor, rc, errors):
    """Always preserve failure records. Finalize before closing the journal."""
    result = dict(run_id=folder.name, started=rc is not None, exit_code=rc, errors=errors)
    if s is None:
        return result
    public = reference is None
    result.update(
        sent=s.sent,
        withdrawn=s.withdrawn,
        revocation=s.revocation,
        feed=len(s.rows),
        decisions=len(s.decisions),
        xr=s.host.evidence if public and s.host else {},
    )
    try:
        save_frames(folder, s)
        if public:
            store(folder / "gate_evidence.json", gate_evidence(s))
        else:
            result["reference"] = s.evidence
    except Exception as exc:
        errors.append("evidence:" + type(exc).__name__)
    # The physical scorer is blind to assignments, claims and transport outcomes.
    score = {}
    try:
        score = judge.score(folder, MobileRequest(folder.name).goal_xy)
    except Exception as exc:
        errors.append("physical:" + type(exc).__name__)
    result.update(score=score, receipts_ok=False)
    try:
        if public:
            require(supervisor is not None, "missing supervisor")
            task = supervisor.task
            result.update(online=asdict(task.query()), trace=task.trace)
            if errors and task.query().reason == "eof_pending_evidence":
                # An export error prevents a successful public settlement.
                task._set("unknown", "evidence_io_error")
            final = supervisor.finish()
            result["task"] = asdict(final)
            require(
                task.reconcile() == final == read_terminal(folder, folder.name, s.session_id),
                "terminal conflict",
            )
            result["agent"] = task.policy.summary()
        else:
            result["agent"] = s.policy.summary()
    except Exception as exc:
        errors.append("terminal:" + type(exc).__name__)
    try:
        apps = score.get("applications", [])
        rows, extra = s.journal.reconcile(apps) if public else reference.receipts(s, apps)
        result.update(ledger=rows, extra=extra)
        result["receipts_ok"] = bool(
            rows
            and not extra
            and not errors
            and (not public or supervisor.receipt_digest)
            and [r["request"] for r in rows if r["state"] != "withdrawn"]
            == list(s.sent)
            == [a["id"] for a in apps]
            and all(
                (
                    r["state"] == "withdrawn"
                    and r["request"] not in s.sent
                    and r["application"] is None
                )
                or (
                    r["state"] == "sent"
                    and r["received"]
                    and r["application"]["level"] in ("drive", "inferred")
                )
                for r in rows
            )
        )
    except Exception as exc:
        errors.append("ledger:" + type(exc).__name__)
    return result


def _run(folder, cmd, options, reference):
    parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    key = secrets.randbelow(2**27) + 1
    req = MobileRequest(folder.name)
    s = proc = supervisor = host = None
    errors = []
    rc = None
    try:
        if reference is None:
            s = System0Session(
                parent,
                key,
                folder,
                async_rt=options["async_rt"],
                scheduler=options["scheduler"],
                delay_ms=options["delay_ms"],
            )
            host = XRHost(s.dispatch_callback) if options["transport"] == "xr" else None
            s.host = host
            task = Runtime.mobile(req, s, provider)
        env = dict(
            os.environ,
            R34_ISLAND="1",
            CHANNEL=str(child.fileno()),
            TOKEN=str(key),
            OCS2_CODEGEN_DIR=str(folder / "cache"),
            ASYNC_REALTIME=str(int(options["async_rt"])),
        )
        with host or nullcontext(), (folder / "plant.log").open("xb") as log:
            island13.verify_isolation()
            require(digest(Path(cmd[0])) == settle.PLANT, "untrusted plant")
            proc = subprocess.Popen(
                cmd,
                cwd=folder,
                pass_fds=[child.fileno()],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            store(
                folder / "start.json",
                dict(pid=proc.pid, ns=time.monotonic_ns(), run_id=req.task_id),
            )
            child.close()
            if reference is None:
                supervisor = settle.SupervisedRun(task, proc)
                task.run()
            else:
                local = Path("/proc") / str(proc.pid)
                require(
                    proc.poll() is None
                    and (local / "cwd").resolve() == folder
                    and digest((local / "exe").resolve()) == settle.PLANT,
                    "reference child",
                )
                s = reference.run(parent, key, req, folder)
                if s.evidence.get("failure"):
                    errors.append("reference:" + s.evidence["failure"])
    except Exception as exc:
        errors.append("transport:" + type(exc).__name__)
    finally:
        child.close()
        try:
            parent.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        if proc:
            try:
                rc = proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                errors.append("child_stop_timeout")
                proc.kill()  # only this newly-created, isolated child
                rc = proc.wait()
        if s and reference is None and s.thread:
            s.thread.join(3)
            if s.thread.is_alive():
                errors.append("receiver_did_not_stop")
        parent.close()
    try:
        return collect(folder, s, reference, supervisor, rc, errors)
    finally:
        if reference is None and s and s.journal:
            s.journal.close()


def execute_cell(context, cell, inputs, lines, reference=None):
    """An absent approval, unknown cell or existing directory is fatal."""
    from .matrix13 import check_child

    check_child(context, cell)
    folder = Path(os.environ["RUA_R35B_OUTPUT_ROOT"]) / cell["run_id"]
    require((cell["transport"] == "reference") == bool(reference), "wrong transport")
    cmd, assets, cache = island13.prepare(folder, lines)
    require(assets == context["config"]["assets"], "changed frozen assets")
    inputs = dict(
        inputs,
        assets=assets,
        cache=cache,
        judge=digest(Path(judge.__file__)),
        dist=digest(folder / "disturbances.txt"),
        dirty=False,
    )
    store(folder / "inputs.json", inputs)
    try:
        result = _run(folder, cmd, inputs, reference)
    except Exception as exc:
        store(folder / "failure.json", dict(error=type(exc).__name__, run_id=cell["run_id"]))
        seal(folder)
        raise
    store(folder / "result.json", result)
    seal(folder)
    return 1 if result["errors"] else 0
