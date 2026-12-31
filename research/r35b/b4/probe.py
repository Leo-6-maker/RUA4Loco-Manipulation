"""CPU only. Real XR loopback with a synthetic idle source and a Unix memory sink."""

import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
from research.r35b import xr_veto_probe as sandbox  # noqa: E402
from research.r35b.b4.phase import DESC, PhaseDispatch, allocations  # noqa: E402
from research.r35b.xr import XRHost  # noqa: E402
from rua.backends.system0 import COMMAND, System0Session  # noqa: E402
from rua.harness.mobile import IDLE, primitive  # noqa: E402


def sample(tick, active):
    row = [0.0] * 52
    row[:7] = [tick, 1 + tick / 100, 1 + tick / 100, time.monotonic_ns(), 2, 1, active]
    row[14] = row[48] = 1
    row[28] = 15
    row[45] = 55
    return struct.pack("<52d", *row)


def once(cell, folder):
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    b.settimeout(2)
    s = System0Session(a, 11, folder, async_rt=True, scheduler=cell["scheduler"])
    endpoint = PhaseDispatch(s, cell)
    issued = []
    n = cell["arm_ordinal"]

    def observe(tick, active):
        b.sendall(sample(tick, active))
        return s.observe()

    try:
        with XRHost(endpoint) as host:
            s.host = host
            s.bind("memory-only")
            s.propose(observe(0, 0), IDLE, DESC)
            for i in range(1, n):
                s.propose(
                    observe(i * 20, issued[-1] if issued else 0),
                    primitive(1, 1000 + i, 1, (0.01, 0.0, 0.0), 0.55),
                    DESC,
                )
                issued.append(int(COMMAND.unpack(b.recv(COMMAND.size))[1]))
            # The source publishes every 10 ms and drains the sink once, after
            # publishing. It has no dynamics, safety authority or robot state.
            tick = 20 * n
            row = observe(tick, issued[-1])
            t0 = int(row[3])

            def source():
                for i in range(1, 25):
                    time.sleep(max(0, (t0 + i * 10_000_000 - time.monotonic_ns()) / 1e9))
                    b.sendall(sample(tick + i, issued[-1]))
                    b.setblocking(False)
                    try:
                        data = b.recv(COMMAND.size)
                    except BlockingIOError:
                        continue
                    return i, time.monotonic_ns(), int(COMMAND.unpack(data)[1])
                raise TimeoutError("no memory packet")

            with ThreadPoolExecutor(1) as pool:
                result = pool.submit(source)
                s.propose(row, primitive(1, 1000 + n, 1, (0.01, 0.0, 0.0), 0.55), DESC)
                phase, rx, cid = result.result()
            trace = endpoint.trace[0]
            sandbox.require(cid == trace["cid"] == 1000 + n and len(endpoint.trace) == 1)
            rpc = host.evidence["requests"][-1]
            sandbox.require(rpc["correlated"] and rpc["completion"] == "commands_sent")
            return dict(
                ordinal=n,
                scheduler=cell["scheduler"],
                target=cell["rx_target_minus_proposal_ticks"],
                memory_drain=phase,
                status=trace["status"],
                release=trace["release_tick"] - tick,
                gate=s.checks[cid]["latest_tick"] - tick,
                wait_ms=(trace["release_ns"] - trace["enter_ns"]) / 1e6,
                sink_ms=(rx - t0) / 1e6,
                return_ms=(rpc["end_ns"] - t0) / 1e6,
                callback_ms=(rpc["dispatch_ns"] - t0) / 1e6,
                visible_frames_at_write=s.sent[cid]["latest_tick"] - tick,
                selected_tool=rpc["tool"],
                xr_revision=host.evidence["upstream"]["revision_claim"],
            )
    finally:
        s.close()
        b.close()


def main():
    sandbox.require(
        os.readlink("/proc/self/ns/net") != os.environ["RUA_HOST_NET"]
        and socket.if_nameindex() == [(1, "lo")]
    )
    sandbox.require(set(os.listdir("/dev")) == {"null", "shm", "random", "urandom", "zero"})
    sandbox.require(all(os.statvfs(p).f_flag & os.ST_RDONLY for p in (ROOT, sandbox.CACHE)))
    sandbox.require(
        not any(
            k in os.environ
            for k in ("CHANNEL", "TOKEN", "ROS_MASTER_URI", "RUA_XR_ROOT", "RUA_XR_PYTHON")
        )
    )
    cells = allocations()
    out = dict(
        fixture="synthetic feedback, memory drain only",
        physical_starts=0,
        physical_writes=0,
        measurements=[],
    )
    for slot in (0, 2, 4, 6, 8, 10):
        with tempfile.TemporaryDirectory() as d:
            out["measurements"].append(once(cells[slot], Path(d)))
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--memory-only"]:
        main()
    elif not sys.argv[1:]:
        sandbox.require(
            Path.cwd() == ROOT
            and subprocess.run(
                ["pgrep", "-x", "testbed.*|rl_sim_mujoco|go2_x5_ocs2_nod|mujoco|plant3.*"],
                stdout=subprocess.DEVNULL,
            ).returncode
            == 1
        )
        prefix, sep, _ = sandbox.INNER.partition("exec .venv/bin/python")
        sandbox.require(bool(sep))
        script = prefix + "exec .venv/bin/python -I -B research/r35b/b4/probe.py --memory-only"
        os.execvpe(
            "flock",
            [
                "flock",
                "-n",
                "-E",
                "75",
                str(Path.home() / ".cache/rua/r35-physics.lock"),
                "unshare",
                "-Urnimpf",
                "--mount-proc",
                "bash",
                "-c",
                script,
            ],
            dict(
                PATH="/usr/bin:/usr/sbin:/bin",
                HOME=str(Path.home()),
                LANG="C.UTF-8",
                TMPDIR="/tmp",
                RUA_HOST_NET=os.readlink("/proc/self/ns/net"),
                OMP_NUM_THREADS="1",
                OPENBLAS_NUM_THREADS="1",
            ),
        )
    else:
        raise SystemExit("no arguments allowed")
