"""Only the registered one-shot D or V stage. No individual cell or resume CLI."""

import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

from research.r36_joint import watch
from research.r36_joint.closeout import checked_refusal
from research.r36_joint.launch import _exchange
from research.r36b import evidence

from . import authority, deadline, grade, island, join, lock, seal
from .design import BRANCH, STAGES, STATE, matrix
from .records import check, data, digest, sha
from .runtime import Execution


def _episode(folder, cell, spawn, monitor):
    run = supervisor = None
    state = dict(exit_code=None)
    try:
        key = secrets.randbelow(2**27) + 1
        channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with channel, child:
            run = Execution(cell, channel, key, folder)
            supervisor = grade.Supervisor(folder, cell, run.task, run.s.session_id)
            _exchange(run, child, spawn, key, folder, state, monitor)
    except Exception as exc:
        state["execution_error"] = type(exc).__name__
        state["detail"] = str(exc)[:240]
    try:
        # No RPC status, grade, policy label, or termination claim enters the physical judgment.
        grade.freeze(folder, cell, exit_code=state["exit_code"], summary=dict(state))
        try:
            if run is not None:
                evidence.archive(run)
        except Exception as exc:
            state["archive_error"] = type(exc).__name__
            state["archive_detail"] = str(exc)[:240]
            grade._write(folder / "archive-error.json", state)
        report = grade.finish(folder, cell, supervisor=supervisor, verify=join.verify)
        return not any(k.endswith("error") for k in state) and (
            not report["stop_review"] or checked_refusal(folder, report)
        )
    finally:
        if run is not None:
            run.s.close()


def _dispatch(fd, ticket, cells, entries, reference, monitor):
    stage = ticket["stage"]
    root = island.target(stage)
    authority.verify_ticket(ticket)
    c = cells[len(entries)]
    order = c["order"]
    authority.next_cell(c, matrix(stage), entries)
    if entries:
        seal.validate_row(root, cells[order - 2], entries[-1])
    check(not island.old._occupied(), "concurrent experiment")
    monitor.progress("begin", order, fd)
    lock.detached(ticket["E"])
    lock.frozen_tree(stage, reference)
    check(lock.ref("rev-parse", "refs/remotes/origin/" + BRANCH) == ticket["Q"], "changed Q")
    # The stage owns its branch, and never advances it during the batch.
    if order > 1 and c["position"] == 1:
        authority.origin(ticket["E"], ticket["Q"])
    monitor.ready()
    folder = grade.begin(root, c)

    def work(bound):
        bound()
        monitor.ready()
        grade._check(folder, c)
        lock.frozen_tree(stage, reference)
        cmd, assets = island.linux.prepare(folder, c)
        grade._write(
            folder / "inputs.json",
            dict(
                cell=c,
                assets=assets,
                credential=digest(ticket),
                E=ticket["E"],
                Q=ticket["Q"],
                execution=sha(lock.filename(stage)),
                identity=reference["identity"][c["run_id"]],
            ),
        )

        def spawn(channel, key):
            bound()
            grade._check(folder, c)
            check(
                sha(Path(cmd[0])) == assets["testbed34"]
                and sha(folder / "disturbances.txt") == c["script_sha256"]
                and digest(data(folder / "inputs.json")["cell"]) == digest(c)
                and not (folder / "start.json").exists()
                and not island.old._occupied(),
                "changed command or duplicate dispatch",
            )
            grade._write(
                folder / "dispatch.json",
                dict(
                    run_id=folder.name,
                    ns=time.monotonic_ns(),
                    utc=deadline.utc(time.time()),
                    inputs=sha(folder / "inputs.json"),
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
                monitor.progress("spawn", order, fd)
                return subprocess.Popen(
                    cmd,
                    cwd=folder,
                    pass_fds=[channel],
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )

        return _episode(folder, c, spawn, monitor)

    ok = island.isolate(folder, fd, ticket, work)
    if not ok:
        authority.stop(stage, order, "isolated worker, safety, or execution settlement")
    record = seal.collect(root, c, ok)
    entries.append(record)
    if not record["proceed"]:
        authority.stop(stage, order, "unsafe, contradictory, interrupted, or incomplete evidence")
        return False
    monitor.progress("sealed", order, fd)
    return True


def _worker(stage, fd, monitor, prior):
    from .accept import preflight

    cells = matrix(stage)
    ref, verified = preflight(stage, fd, monitor, prior)
    entries = []
    ticket = authority.consume(stage, fd, monitor.clock, verified)
    watch.log("consumed", phase=stage, cells=len(cells), receipt=sha(island.spent(stage)))
    while len(entries) < len(cells):
        if not _dispatch(fd, ticket, cells, entries, ref, monitor):
            seal.close(stage, entries, complete=False)
            return False
    authority.verify_ticket(ticket)
    authority.origin(ticket["E"], ticket["Q"])
    monitor.ready()
    check(not island.old._occupied(), "unreaped physical worker")
    seal.close(stage, entries, complete=True)
    monitor.ready()
    return True


def run(stage):
    """The parent retains the real kernel lock until all of its workers have exited."""
    from .accept import predecessor

    check(stage in STAGES and not os.path.lexists(STATE / "STOP"), "closed")
    with authority.exclusive() as fd:
        authority.status(stage)
        prior, costs = predecessor(stage)
        clock = deadline.Horizon(stage, costs)
        clock.admit()
        ok = False
        try:
            ok = deadline.supervise(clock, lambda channel: _worker(stage, fd, channel, prior))
            if ok:
                island.old.lock_fd(fd)
                seal.verify_batch(stage)
                check(not os.path.lexists(STATE / "STOP") and not island.old._occupied(), "halt")
                watch.log(
                    "complete", phase=stage, seal=sha(island.target(stage) / "batch-seal.json")
                )
            return ok
        except BaseException:
            ok = False
            raise
        finally:
            if not ok and os.path.lexists(island.spent(stage)):
                root = island.target(stage)
                authority.stop(
                    stage, len(list(root.glob("started-*.json"))), "post-consumption interruption"
                )
                with suppress(Exception):
                    seal.interrupted(stage)


def main():
    check(len(sys.argv) == 2 and sys.argv[1] in STAGES, "only D or V")
    stage = sys.argv[1]
    os.umask(0o077)
    ok = False
    try:
        ok = run(stage)
    finally:
        watch.log(
            "returned",
            phase=stage,
            consumed=os.path.lexists(island.spent(stage)),
            stop=os.path.lexists(STATE / "STOP"),
            free=authority.assert_free(),
        )
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
