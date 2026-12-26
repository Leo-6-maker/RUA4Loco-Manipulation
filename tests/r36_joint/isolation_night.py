"""One real namespace, a private proof and an in-memory SDK peer. No plant spawn."""

import fcntl
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path

from research.r35b.b2.intake import load, require
from research.r36_joint import island, lock, sdk, watch
from research.r36b.g1 import authority, grade


def main():
    require(not island.old._occupied(), "occupied")
    with tempfile.TemporaryDirectory(prefix=".j1-namespace-", dir=Path.home()) as scratch:
        home = Path(scratch)
        island.SPENT = home / ".local/state/rua/r36-joint-consumed-v1/r36-j1-pilot32-v1.spent"
        island.old.LOCK = home / "private.flock"
        sample = dict(binding={"offline": "no authority"}, evidence_sha="test only")
        review = "offline"
        batch = home / "private"
        island.preflight(batch)
        header = lock.verify()
        authority._consume(home, sample, review)
        batch.mkdir()
        folder = batch / "test"
        folder.mkdir()
        receipt = folder / "sdk-check.json"

        def check_inside(check, monitor):
            check()
            require(lock.verify() == header, "host inside")
            monitor.progress("spawn", 1, fh.fileno())
            proof = sdk.extended(sdk.group()["10"], "stall")
            check()
            grade._write(
                receipt,
                dict(
                    isolation=True,
                    grant="temporary test only",
                    physical_starts=0,
                    pid_one=os.getpid() == 1,
                    xr_revision=proof["xr_revision"],
                    sink=proof["sink"],
                    replay=proof["durable_replay"],
                    lock=header,
                ),
            )
            return True

        with island.old.LOCK.open("xb") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)

            def no_plant(monitor):
                monitor.progress("begin", 1, fh.fileno())
                ok = island.isolate(
                    folder, fh.fileno(), sample, review, lambda check: check_inside(check, monitor)
                )
                monitor.progress("sealed", 1, fh.fileno())
                return ok

            now = datetime.now(UTC)
            times = {
                k: (now + timedelta(seconds=t)).isoformat()
                for k, t in dict(
                    not_before=-600,
                    latest_batch_start=3000,
                    last_new_cell_before=15000,
                    simulation_stop_by=15300,
                    freeze_work_by=16500,
                ).items()
            }
            with redirect_stdout(sys.stderr):
                require(watch.supervise(times, no_plant), "test island")
            island.old.lock_fd(fh.fileno())
        print(json.dumps(load(receipt), sort_keys=True))


if __name__ == "__main__":
    main()
