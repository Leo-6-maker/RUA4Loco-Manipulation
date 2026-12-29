"""Offline host/clock failure exercises. There is deliberately no plant callback."""

import argparse
import os
import stat
import tempfile
import time
from pathlib import Path

from research.r36_joint import host, watch

from . import authority, deadline, island, lock
from .design import LOCK, OUT, STATE, matrix
from .records import check, create, data, digest, save


def negatives():
    tested = []

    def reject(key, func, *args):
        try:
            func(*args)
        except (ValueError, RuntimeError, FileExistsError):
            tested.append(key)
            return
        raise ValueError("accepted " + key)

    stage = "D"
    cells = matrix(stage)
    first, second = cells[:2]
    authority.next_cell(first, cells, [])
    reject("wrong_matrix", authority.next_cell, dict(first, phase=99), cells, [])
    reject("skip", authority.next_cell, second, cells, [])
    predecessor = dict(order=1, run_id=first["run_id"], proceed=False)
    reject("unsealed", authority.next_cell, second, cells, [predecessor])
    reject("repeat", authority.next_cell, first, cells, [dict(predecessor, proceed=True)])
    with tempfile.TemporaryDirectory() as tmp:
        # The descriptor and path differ from the real credential. This
        # exercise does not call authority.consume or any island dispatcher.
        root = Path(tmp)
        f = root / "D.spent"
        authority.allowed("D", root, root)
        reject("V_without_D", authority.allowed, "V", root, root)
        create(f, b"synthetic", 0o400)
        reject("existing", authority.allowed, "D", root, root)
        reject("double_consume", create, f, b"synthetic")
        create(root / "STOP", b"synthetic", 0o400)
        reject("global_STOP", authority.allowed, "V", root, root)
    check(
        deadline.budget("D")["latest"] == deadline.T0 + 35100
        and deadline.budget("V", [52] * 32)["latest"] == deadline.T0 + 30300
        and deadline.budget("V", [82.1] * 32)["c_s"] == 83,
        "insufficient time allowance",
    )
    reject("partial_cost", deadline.budget, "V", [60] * 31)
    s = deadline.session()
    w, m, b = watch.clocks()
    reject("suspend", deadline.elapsed, s, (w + 30, m, b + 30))
    reject("UTC_jump", deadline.elapsed, s, (w + 3, m, b))
    reject("rollback", deadline.elapsed, s, (w - 3, m, b))
    c = deadline.Horizon(stage)
    c.previous = (w + 10, m, b)
    reject("reverse_time", c.now)
    c = deadline.Horizon(stage)
    c.plan["latest"] = w - 5
    reject("expired", c.admit)
    c = deadline.Horizon(stage)
    c.cutoff = m - 1
    reject("overdue", c.check)
    return tested


def isolation(fd, reference=None, stage="D"):
    """Verify the identical Linux mount/clock/environment boundary, with no actuator."""
    expected = lock.environment_proof()
    with tempfile.TemporaryDirectory(dir=OUT, prefix="r37-cpu-only-") as temp:
        folder = Path(temp) / "one"
        folder.mkdir()

        def inspect(verify):
            verify()
            deadline.session()
            check(
                not os.environ.get("CHANNEL")
                and not os.environ.get("TOKEN")
                and os.statvfs(STATE).f_flag & os.ST_RDONLY
                and os.statvfs(LOCK.parent).f_flag & os.ST_RDONLY == 0
                and not os.statvfs(folder).f_flag & os.ST_RDONLY
                and os.getpid() == 1,
                "bad island",
            )
            actual = lock.environment_proof()
            check(actual == expected, "numeric boundary")
            if reference is not None:
                lock.frozen_tree(stage, reference)
            save(
                folder / "cpu.json",
                dict(
                    host=digest(actual),
                    private_init=os.getpid(),
                    net="lo",
                    devices=sorted(os.listdir("/dev")),
                    files=sorted(x.name for x in folder.iterdir()),
                ),
            )
            return True

        check(island._enter(folder, fd, inspect), "island probe failed")
        return data(folder / "cpu.json")


def process_checks(stage):
    s = LOCK.stat()
    identity = [s.st_dev, s.st_ino]
    watch._locked(identity)

    def abnormal(channel):
        os._exit(91)

    check(not deadline.supervise(_clock(stage), abnormal), "accepted failed child")
    t = _clock(stage)
    t.cutoff = time.monotonic() + 0.4
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)

        def hanging(channel):
            # Open exactly one nested, synthetic worker. The deadline flag
            # must reach it from a different process, not a Python timer.
            def grandchild():
                start = time.monotonic()
                while not channel.cancelled() and time.monotonic() - start < 3:
                    time.sleep(0.02)
                if not channel.cancelled():
                    return False
                create(directory / "cancelled", str(os.getpid()).encode())
                return True

            if island.linux._fork(grandchild):
                create(directory / "reaped", str(os.getpid()).encode())
            return False

        check(not deadline.supervise(t, hanging), "timeout did not stop")
        pids = [int((directory / k).read_text()) for k in ("cancelled", "reaped")]
        check(
            len(set(pids)) == 2 and all(not (Path("/proc") / str(pid)).exists() for pid in pids),
            "leaked test worker",
        )
    return ["abnormal_exit", "timeout", "cooperative_stop", "subtree_reaped"]


def _clock(stage):
    return deadline.Horizon(stage, () if stage == "D" else [75] * 32)


def exercise(stage, ref=None):
    # No credential is created or loaded by this check. Synthetic budgets
    # serve only to exercise monitor branches. Actual V uses sealed D costs.
    check(authority.assert_free(), "already owned")
    with authority.exclusive() as fd:
        cap = host.capacity()
        report = dict(
            denials=negatives(),
            boundary=isolation(fd, ref, stage),
            resources=dict(
                enough=min(cap["free_bytes"], cap["min_backing_free"]) > cap["required_bytes"],
                required=cap["required_bytes"],
            ),
            process=process_checks(stage),
        )
        check(stat.S_ISREG(os.fstat(fd).st_mode), "wrong lock")
    check(authority.assert_free(), "held after return")
    report["denials"].append("unlocked")
    return report


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("stage", choices=("D", "V"))
    args.add_argument("output", type=Path)
    args.add_argument("--locked", action="store_true")
    parsed = args.parse_args()
    item = data(lock.filename(parsed.stage)) if parsed.locked else None
    save(parsed.output, exercise(parsed.stage, item))
