"""Default closed. Only one future jointly approved, ordered pilot can run.

No per-cell CLI, approval file argument, worker command or resume mode.
The v1 and conditional gates share one in-lock dispatch implementation.
"""

import argparse
import json
import os
import secrets
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from functools import partial
from pathlib import Path

from research.r35b.b2.intake import digest, load, require, same, unique
from research.r36b import evidence
from research.r36b.allocation import ROOT, allocations
from research.r36b.g1 import authority, grade, join
from research.r36b.g1.port import public_xr

from . import closeout, island
from .lock import plugin, verify


def _ready(run, future):
    """The actual SDK and sole socket receiver must be live before plant launch."""
    deadline = time.monotonic() + 30
    while not (run.task._bound and run.s.thread and run.s.thread.is_alive()):
        if future.done():
            future.result()
            raise ValueError("early XR stop")
        require(time.monotonic() < deadline, "XR not ready")
        time.sleep(0.002)
    sdk = load(ROOT / "reports/r36b/g1/environment.json")["sdk"]
    seen = run.host.evidence["upstream"]
    require(
        run.initial["owner"] == run.s.initial_owner == run.host.owner
        and run.s.session_id == run.initial["session_id"]
        and all(same(seen[k], v) for k, v in sdk["archive"].items())
        and same(seen["modules"], sdk["modules"])
        and same(seen["descriptors"], sdk["expected_descriptors"])
        and same(seen["versions"], sdk["packages"]),
        "unconfirmed XR binding",
    )


def _exchange(run, child, spawn, key, folder, state, monitor=None):
    # PublicRun owns opening/closing XR. Do not duplicate its policy/session loop.
    process = None
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(run.run, cancel_when=monitor.cancelled if monitor else None)
        try:
            _ready(run, future)
            process = spawn(child.fileno(), key)
            child.close()
            grade._write(folder / "start.json", dict(run_id=folder.name, ns=time.monotonic_ns()))
            future.result(timeout=150)
        finally:
            child.close()
            if not future.done():
                with suppress(OSError):
                    run.s.channel.shutdown(socket.SHUT_RDWR)
            if process is not None:
                try:
                    state["exit_code"] = process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()  # only this newly created child inside the namespace
                    state["exit_code"] = process.wait()
                    raise
            if run.s.thread:
                run.s.thread.join(3)
                require(not run.s.thread.is_alive(), "receiver did not close")


def _finish(folder, cell, state, run, supervisor, h2):
    # No dependency on EOF, a valid caller record, or transport success.
    grade.freeze(folder, cell, exit_code=state["exit_code"], summary=dict(state))
    try:
        if run is not None:
            evidence.archive(run)
    except Exception as e:
        state["archive_error"] = type(e).__name__
        state["archive_detail"] = str(e)[:240]
        grade._write(folder / "archive-error.json", dict(state))
    try:
        report = grade.finish(
            folder, cell, supervisor=supervisor, verify=partial(join.verify, h2=h2)
        )
    finally:
        if run is not None:
            run.s.close()
    clean = not any(k.endswith("error") for k in state)
    return clean and (not report["stop_review"] or closeout.checked_refusal(folder, report))


def _episode(folder, cell, spawn, monitor=None):
    h2 = run = supervisor = None
    state = dict(exit_code=None)
    try:
        h2 = plugin(cell)
        key = secrets.randbelow(2**27) + 1
        channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with channel, child:
            run = public_xr(cell, channel, key, folder, h2=h2)
            supervisor = grade.Supervisor(folder, cell, run.task, run.s.session_id)
            _exchange(run, child, spawn, key, folder, state, monitor)
    except Exception as exc:
        state["execution_error"] = type(exc).__name__
        state["detail"] = str(exc)[:240]
    return _finish(folder, cell, state, run, supervisor, h2)


def _physical_row(folder, cell):
    """Do not inherit acceptance or elapsed time from a failed settlement."""
    grade._check(folder, cell)
    p = load(folder / "physical.json")
    require(same(p["sources"], grade._sources(folder)), "physical evidence changed")
    if (folder / "termination.json").exists():
        termination = load(folder / "termination.json")
        require(
            termination["physical"] == digest(folder / "physical.json")
            and termination["ticket"] == digest(grade._ticket(folder)),
            "unbound physical verdict",
        )
    if p["at42"] is True:
        require(
            all(p.get(k) is True for k in ("safe", "clean_end", "full_window"))
            and set(p["sources"]) == set(grade.blind.FILES)
            and all(p["sources"].values()),
            "uncorroborated physical success",
        )
        evidence.identity(cell, folder, p)
    out = grade._empty()
    protected = p.get("safety_stop") is True
    for name, field in (("assessment.json", "criteria"), ("grade.json", "row")):
        # Execution sidecars may themselves be the failed seal. Preserve
        # affirmative violations without making them a prerequisite for scoring.
        with suppress(OSError, ValueError, KeyError, TypeError, AttributeError):
            known = load(folder / name)[field]
            if known.get("unauthorized") is True:
                out["unauthorized"] = True
            protected |= known.get("safety_stop") is True
    row = grade._row(folder, p, out, protected)
    grade._validate(row)
    return row


def _seal(folder, cell, ok):
    """Host-side validation and post-settlement seal, including abnormal exits."""
    grade._check(folder, cell)
    # Namespace setup or a worker may have crashed before normal collection.
    if not (folder / "physical.json").exists():
        grade.freeze(folder, cell, exit_code=None, summary=dict(error="worker interrupted"))
        ok = False
    if not (folder / "joining.json").exists() and (folder / "termination.json").exists():
        grade.finish(folder, cell)
        ok = False
    if not (folder / "grade.json").exists():
        # A crash inside settlement must not silently remove a blind score.
        row = _physical_row(folder, cell)
        grade._write(folder / "physical-only.json", dict(row=row, stop_review=True))
        ok = False
    files = {p.name: digest(p) for p in sorted(folder.iterdir()) if p.is_file()}
    seal = folder.parent / f"checked-{cell['order']:03}.json"
    grade._write(seal, dict(run_id=folder.name, worker_ok=ok, files=files))
    require(
        all(digest(folder / name) == h for name, h in load(seal)["files"].items()),
        "changed cell output",
    )
    report = load(folder / ("grade.json" if "grade.json" in files else "physical-only.json"))
    row = report["row"]
    grade._validate(row)
    require(row["run_id"] == cell["run_id"], "foreign grade")
    if ok:
        evidence.sealed(folder, files["hashes.json"])
        require(
            {
                "start.json",
                "dispatch.json",
                "inputs.json",
                "causal.json",
                "caller.json",
                "recovered.json",
            }
            <= files.keys()
            and same(report["physical"], load(folder / "physical.json"))
            and load(folder / "inputs.json")["cell"] == cell
            and report["exit_code"] == 0
            and not report["errors"],
            "incomplete cell evidence",
        )
        session = load(folder / "binding.json")["session_id"]
        grade.reconcile(folder, folder.name, session)
    return row, ok is True and (
        report["stop_review"] is False or closeout.checked_refusal(folder, report)
    )


def _record(folder, cell, ok, rows):
    """A seal error halts the pilot, but must not remove this assignment."""
    try:
        row, proceed = _seal(folder, cell, ok)
    except Exception as failure:
        incident = dict(
            run_id=folder.name, stop_review=True, error=type(failure).__name__, reason=str(failure)
        )
        try:
            row = _physical_row(folder, cell)
        except Exception as exc:
            incident["physical_error"] = f"{type(exc).__name__}: {exc}"
            unknown = dict(at42=None, safety_stop=None, collision=None, floor_drop=None)
            row = grade._row(folder, unknown, grade._empty(), False)
        rows.append(row)
        try:
            grade._write(
                folder.parent / f"seal-failure-{cell['order']:03}.json", dict(incident, row=row)
            )
        except Exception as exc:
            failure.add_note(f"failed to persist seal incident: {exc}")
        raise
    rows.append(row)
    return proceed


def _reviews():
    main = authority._git("rev-parse", "refs/remotes/origin/main")
    version = authority._git("rev-parse", "HEAD")
    grant = json.loads(
        authority._git("show", f"{main}:{authority.APPROVAL}"), object_pairs_hook=unique
    )
    return grant, version, main


class _Batch:
    """Only constructed by a preflight bound to a gate. No output before consumption."""

    def __init__(self, root, grant, main, lock, options, *, monitor=None, checks=None):
        self.root, self.grant, self.main, self.lock, self.options = root, grant, main, lock, options
        self.monitor, self.checks = monitor, checks
        self.rows = []
        self.begun = self.closed = False

    def close(self):
        if not self.begun or self.closed:
            return
        self.closed = True
        root, rows = self.root, self.rows
        grade._write(root / "rows.json", rows)
        grade._write(root / "aggregate.json", grade.aggregate(rows))
        grade._write(
            root / "batch-seal.json",
            {p.name: digest(p) for p in sorted(root.iterdir()) if p.is_file()},
        )

    def dispatch(self, cell, fd):
        root, grant, main, lock, options = self.root, self.grant, self.main, self.lock, self.options
        rows, monitor = self.rows, self.monitor
        require(
            not self.closed and (self.begun or cell["order"] == 1), "closed or wrong first cell"
        )
        if monitor:
            monitor.progress("begin", cell["order"], fd)
        if not self.begun:
            root.mkdir(mode=0o700)
            self.begun = True
            grade._sync(root.parent)
            grade.assign(root, allocations())
            grade._write(root / "authority.json", dict(grant=grant, review_sha=main))
            if self.checks is not None:
                grade._write(root / "preflight.json", self.checks)
        require(cell == allocations()[len(rows)], "unexpected allocation")
        require(len(rows) + 1 == cell["order"] and verify() == lock, "order or lock changed")
        folder = grade.begin(root, cell)

        def work(check):
            check()
            grade._check(folder, cell)
            require(verify() == lock, "isolated host drift")
            cmd, assets = island.prepare(folder, cell)
            grade._write(
                folder / "inputs.json",
                dict(cell=cell, assets=assets, review_sha=main, **options),
            )

            def spawn(channel, key):
                # No independent bootstrap or replay path. This capability
                # dies with its fork, whose descendants never inherit it.
                check()
                grade._check(folder, cell)
                require(
                    digest(Path(cmd[0])) == assets["testbed34"]
                    and digest(folder / "disturbances.txt") == cell["script_sha256"],
                    "changed plant or script",
                )
                grade._write(
                    folder / "dispatch.json",
                    dict(
                        run_id=folder.name,
                        ns=time.monotonic_ns(),
                        inputs=digest(folder / "inputs.json"),
                    ),
                )
                env = dict(
                    os.environ,
                    R34_ISLAND="1",
                    CHANNEL=str(channel),
                    TOKEN=str(key),
                    OCS2_CODEGEN_DIR=str(folder / "cache"),
                    ASYNC_REALTIME="1",
                )
                with (folder / "plant.log").open("xb") as log:
                    if monitor:
                        monitor.progress("spawn", cell["order"], fd)
                    return subprocess.Popen(
                        cmd,
                        cwd=folder,
                        pass_fds=[channel],
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )

            return _episode(folder, cell, spawn, monitor)

        try:
            ok = island.isolate(folder, fd, grant, main, work)
        except BaseException as interrupted:
            try:
                _record(folder, cell, False, rows)
            except Exception as exc:
                interrupted.add_note(f"secondary seal failure: {exc}")
            raise
        proceed = _record(folder, cell, ok, rows)
        if monitor:
            monitor.progress("sealed", cell["order"], fd)
        return proceed


def launch(root):
    grant, version, main = _reviews()
    lock = verify()
    options = dict(execution_sha=version, lock_sha256=lock)
    authority.validate(grant, **options)

    def preflight():
        require(verify() == lock, "changed execution lock")
        return island.preflight(root)

    with authority.guard(grant, **options, review_sha=main, preflight=preflight) as ticket:
        batch = _Batch(root, grant, main, lock, options)
        try:
            count = ticket.run(batch.dispatch)
            require(count == len(batch.rows) == 160, "incomplete ordered matrix")
            return count
        finally:
            batch.close()


def main(argv=None):
    cli = argparse.ArgumentParser(allow_abbrev=False)
    cli.add_argument("--launch", type=Path, metavar="NEW_ABSOLUTE_OUTPUT")
    args = cli.parse_args(argv)
    if args.launch is None:
        print(
            json.dumps(
                dict(launch_allowed=False, physical_starts=0, approval_path=authority.APPROVAL)
            )
        )
        return 0
    try:
        count = launch(args.launch)
    except Exception as exc:
        print(json.dumps(dict(stopped=True, error=type(exc).__name__, reason=str(exc)[:180])))
        return 1
    print(json.dumps(dict(completed=count)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
