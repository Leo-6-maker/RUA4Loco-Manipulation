"""Control-free OS process pair. The receiver sees EOF independently of client status."""

import json
import subprocess
import sys
from pathlib import Path

from r8_life import HERE, isolated


def supervise(path, label):
    reader = [sys.executable, "-Bu", str(HERE / "r9_worker.py")]
    with (path / "stderr.log").open("xb") as error:
        with subprocess.Popen(
            [*reader, "receiver"],
            cwd=path,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=error,
        ) as receiver:
            fds = receiver.stdin.fileno(), receiver.stdout.fileno()
            with subprocess.Popen(
                [*reader, label, *map(str, fds)], cwd=path, pass_fds=fds, stderr=error
            ) as caller:
                receiver.stdin.close()
                receiver.stdout.close()
                rc = caller.wait(timeout=10)
            leaf = receiver.wait(timeout=5)
    result = dict(caller_pid=caller.pid, receiver_pid=receiver.pid, caller=rc, receiver=leaf)
    (path / "status.json").write_text(json.dumps(result))
    if rc != (71 if label == "crash" else 0) or leaf != 0:
        raise RuntimeError(f"process failure {label} {result}")


if __name__ == "__main__":
    isolated()
    for label in json.loads(Path("contract.json").read_bytes())["M1"]:
        path = Path(label)
        path.mkdir()
        supervise(path, label)
