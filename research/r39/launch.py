"""R39 contiguous groups only. No cell, retry or legacy batch entry point."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

from research.r36_joint import watch
from research.r37 import authority, deadline, grade, island, lock, seal
from research.r37.launch import _episode
from research.r37.records import ROOT, canonical, check, create, data, digest, save, sha
from research.r38 import tail

from . import host
from .design import CAMPAIGN, GRANT, STAGES, STATE, H, M, matrix, spent, target


def burn(stage, fd, preflight, clock):
    root = target(stage)
    check(grade.assign(root, stage) == preflight["matrix"], "wrong group")
    grade._write(root / "preflight.json", preflight)
    grade._sync(root.parent)
    ticket = dict(
        id=CAMPAIGN + "-" + stage,
        stage=stage,
        M=M,
        H=H,
        E=preflight["E"],
        session=host.SESSION,
        grant=GRANT,
        matrix=preflight["matrix"],
        preflight=sha(root / "preflight.json"),
        utc=deadline.utc(time.time()),
        ns=time.monotonic_ns(),
    )
    island.old.lock_fd(fd)
    clock.admit(3)
    create(spent(stage), canonical(ticket), 0o400)
    watch.log("consumed", phase=stage, cells=clock.plan["cells"], receipt=sha(spent(stage)))
    return ticket


def verify(fd, ticket):
    host.session()
    island.old.lock_fd(fd)
    stage = ticket["stage"]
    root = target(stage)
    marker = spent(stage)
    check(
        marker.resolve() == marker
        and marker.stat().st_nlink == 1
        and marker.read_bytes() == canonical(ticket)
        and sha(root / "preflight.json") == ticket["preflight"]
        and sha(root / "assigned.json") == ticket["matrix"] == digest(matrix(stage))
        and sha(tail.PLANT) == tail.BINARY_SHA
        and not island.old._occupied(),
        "stopped or changed",
    )


def cell(fd, ticket, c, monitor):
    order = c["order"]
    root = target(ticket["stage"])
    verify(fd, ticket)
    host.version(ticket["E"])
    monitor.progress("begin", order, fd)
    folder = grade.begin(root, c)

    def work(bound):
        for location in (tail.STATE, STATE):
            subprocess.run(["mount", "--bind", location, location], check=True)
            subprocess.run(["mount", "-o", "remount,bind,ro", location], check=True)
            check(os.statvfs(location).f_flag & os.ST_RDONLY, "state writable")
        bound()
        verify(fd, ticket)
        check(os.statvfs(STATE).f_flag & os.ST_RDONLY and ROOT == Path.cwd(), "unconfined state")
        monitor.ready()
        grade._check(folder, c)
        cmd, assets = island.linux.prepare(folder, c)
        check(assets == data(root / "preflight.json")["assets"]["original"], "asset lock")
        cmd[0] = str(tail.PLANT)
        grade._write(
            folder / "inputs.json",
            dict(
                cell=c,
                assets=assets,
                actual_testbed=tail.BINARY_SHA,
                credential=digest(ticket),
                E=ticket["E"],
                plan=M,
            ),
        )

        def spawn(channel, key):
            bound()
            verify(fd, ticket)
            grade._check(folder, c)
            check(
                sha(folder / "disturbances.txt") == c["script_sha256"]
                and data(folder / "inputs.json")["cell"] == c
                and not (folder / "start.json").exists(),
                "inputs",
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

        # Per-cell XR exchange, anonymous freeze first, receipt then cold read.
        # No R36/R37/R38 campaign entry, dispatch, ticket or worker is invoked.
        return _episode(folder, c, spawn, monitor)

    ok = island._enter(folder, fd, work)
    record = seal.collect(root, c, ok)
    if record["proceed"]:
        check(record["status"] == "normal", "incomplete HOLD")
        monitor.progress("sealed", order, fd)
    return record


def group(stage, fd, proof, monitor):
    ticket = burn(stage, fd, proof, monitor.clock)
    entries = []
    for c in matrix(stage):
        monitor.ready()
        check(c["order"] == len(entries) + 1, "not next cell")
        r = cell(fd, ticket, c, monitor)
        entries.append(r)
        if not r["proceed"]:
            seal.close(stage, entries, complete=False)
            return False
    verify(fd, ticket)
    seal.close(stage, entries, complete=True)
    return True


def run(stage):
    check(stage in STAGES, "not an R39 group")
    os.umask(0o077)
    e = lock.ref("rev-parse", "HEAD")
    with authority.exclusive() as fd:
        proof, clock = host.preflight(stage, e)
        clock.admit()
        ok = False
        try:
            if deadline.supervise(clock, lambda ch: group(stage, fd, proof, ch)):
                island.old.lock_fd(fd)
                check(not island.old._occupied(), "unreaped physics")
                seal.verify_batch(stage)
                host.session()
                watch.log("complete", phase=stage, seal=sha(target(stage) / "batch-seal.json"))
                ok = True
        finally:
            if not ok and os.path.lexists(spent(stage)):
                with suppress(FileExistsError):
                    save(
                        STATE / "STOP",
                        dict(
                            stage=stage,
                            started=len(list(target(stage).glob("started-*.json"))),
                            utc=deadline.utc(time.time()),
                            reason="protection, interruption or evidence conflict",
                        ),
                    )
                seal.interrupted(stage)
    return ok


if __name__ == "__main__":
    check(len(sys.argv) == 2, "one registered group")
    try:
        if not run(sys.argv[1]):
            raise SystemExit(1)
    finally:
        watch.log("returned", free=authority.assert_free(), stop=(STATE / "STOP").exists())
