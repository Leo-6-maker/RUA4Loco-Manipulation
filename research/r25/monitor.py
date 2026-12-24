"""Record the current generation without changing clocks."""

import json
import os
import subprocess
import time
from pathlib import Path

from r22_clock_guard import discipline, healthy, timer, unbroken


def main(p):
    fd, _ = timer()
    try:
        for n in range(3600):
            if (p / "monitor.finish").exists():
                break
            t = time.monotonic_ns()
            kernel = discipline()
            r = dict(
                at=t,
                boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                kernel=kernel,
                ok=healthy(kernel),
                no_step=unbroken(fd),
                real=time.time_ns(),
                end=time.monotonic_ns(),
            )
            if not n % 15:
                r.update(
                    track=subprocess.getoutput(
                        "cd /mnt/c; /mnt/c/Windows/System32/wsl.exe --system --exec chronyc -h ::1 -c tracking"
                    ),
                    state=subprocess.getoutput(
                        "timedatectl show -p NTPSynchronized; timedatectl timesync-status"
                    ),
                )
            print(json.dumps(r), flush=True)
            time.sleep(0.95)
    finally:
        os.close(fd)


if __name__ == "__main__":
    main(Path(os.environ["O"]))
