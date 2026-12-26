"""The only v2 entry. A check issues no ticket. No output, SHA or matrix argument."""

import argparse
import json
import os
from datetime import UTC, datetime

from research.r35b.b2.intake import digest, load, require, same
from research.r36b.g1 import authority, grade
from scripts import r36_j1_gate as gate

from . import host, island, launch, lock, proof, watch


def _grant(binding, q):
    grant = dict(binding=binding, evidence_sha=q)
    review = binding["authorization_sha"]
    proof_size = len(json.dumps(dict(grant=grant, review_sha=review), sort_keys=True).encode())
    require(0 < proof_size <= 4096, "oversize production proof")
    return grant, review, proof_size


def inspect(binding, q, clock):
    require(
        gate._text("branch", "--show-current") == ""
        and binding["authorization_sha"] == host.MAIN
        and gate._text("rev-parse", "HEAD") == binding["execution_sha"],
        "detached E required",
    )
    clock.admit(90)
    require(
        not os.path.lexists(island.SPENT) and island.SPENT.resolve() == island.SPENT,
        "spent or unsafe store",
    )
    e = binding["execution_sha"]
    require(island.preflight(host.OUTPUT) is True, "host inputs")
    require(host.verify() == binding["lock_sha256"], "execution digest")
    groups = proof.verify(binding, q)
    ci = host.ci_set(e, q)
    require(
        island.preflight(host.OUTPUT) is True and host.verify() == binding["lock_sha256"],
        "host drift",
    )
    resources = host.capacity()
    inner = lock.verify()
    clock.admit(90)
    return dict(
        utc=datetime.now(UTC).isoformat(),
        checks=groups,
        ci=ci,
        resources=resources,
        joint_lock=inner,
    )


def _worker(monitor):
    batch = None

    def preflight(binding, q_sha):
        nonlocal batch
        require(batch is None, "second preflight")
        grant, review, size = _grant(binding, q_sha)
        checks = inspect(binding, q_sha, monitor.clock)
        checks["proof_bytes"] = size
        watch.log(
            "preflight",
            q=q_sha,
            e=binding["execution_sha"],
            ci={k: v["id"] for k, v in checks["ci"].items()},
            proof_bytes=size,
        )
        options = dict(execution_sha=binding["execution_sha"], lock_sha256=binding["lock_sha256"])
        batch = launch._Batch(
            host.OUTPUT,
            grant,
            review,
            checks["joint_lock"],
            options,
            monitor=monitor,
            checks=checks,
        )
        monitor.ready()
        return True

    def cell_and_seal(cell, fd):
        require(batch is not None and not batch.closed, "not preflighted")
        proceed = False
        try:
            require(
                host.files() == load(host.EXEC)["source_files"]
                and digest(host.EXEC) == batch.options["lock_sha256"]
                and gate._text("rev-parse", "HEAD") == batch.options["execution_sha"]
                and not gate._text("status", "--porcelain", "--untracked-files=all"),
                "changed E",
            )
            require(host.capacity()["free_bytes"] > 0, "host lost")
            valid = batch.dispatch(cell, fd)
            if valid:
                folder = host.OUTPUT / cell["run_id"]
                fresh = grade.freeze_physical(
                    folder,
                    host.OUTPUT / f"reread-{cell['order']:03}.json",
                    grade.goal_history(cell["template"]),
                    cell["origin_step"],
                    exit_code=0,
                )
                if not (
                    same(fresh, load(folder / "physical.json"))
                    and fresh["at42"] is batch.rows[-1]["at42"]
                ):
                    if batch.rows[-1]["at42"] is True:
                        batch.rows[-1].update(at42=None, status="missing")
                    raise ValueError("independent host reread conflict")
            proceed = valid
            island.old.lock_fd(fd)
            monitor.ready()
            watch.log(
                "review",
                order=cell["order"],
                proceed=proceed,
                checked=digest(host.OUTPUT / f"checked-{cell['order']:03}.json"),
            )
            return proceed is True
        finally:
            if not proceed or cell["order"] == 160:
                batch.close()

    try:
        count = gate.run(preflight, cell_and_seal)
        require(batch.closed and len(batch.rows) == count == 160, "incomplete run")
        watch.log("complete", count=count)
        return True
    finally:
        if batch is not None:
            batch.close()


def main(argv=None):
    cli = argparse.ArgumentParser(allow_abbrev=False)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument(
        "--verify", action="store_true", help="read-only detached-E verification, no authority"
    )
    mode.add_argument("--execute", action="store_true", help="spend once, after all locked checks")
    args = cli.parse_args(argv)
    if not (args.verify or args.execute):
        print(json.dumps(dict(physical_starts=0, launch_allowed=False, source=gate.PERMIT)))
        return 0
    os.umask(0o077)
    try:
        times = host.permit()["deadline"]
        if args.verify:
            g, row, q = gate._checkout(authority)
            gate._remote(host.MAIN, q)
            _grant(row, q)
            checks = inspect(row, q, watch.Horizon(times))
            watch.log("offline", checks=checks, physical_starts=0, consumed=False)
            return 0
        return 0 if watch.supervise(times, _worker) else 1
    except Exception as error:
        watch.log("refused", error=type(error).__name__, reason=str(error)[:180])
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
