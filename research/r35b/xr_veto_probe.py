"""Loopback SDK veto probe, no plant. Run with .venv/bin/python -I -B from the root."""

import hashlib
import json
import os
import socket
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = Path.home() / ".cache/rua-r18-v2"
INNER = r"""
set -euo pipefail
umask 077
[[ $(readlink /proc/self/ns/net) != "$RUA_HOST_NET" ]]
mount --make-rprivate /
ip link set lo up
mount -t tmpfs tmpfs /tmp
mount -t tmpfs tmpfs /run
mkdir /tmp/min-dev
for i in null random urandom zero; do
    touch /tmp/min-dev/$i
    mount --bind /dev/$i /tmp/min-dev/$i
done
mount -t tmpfs tmpfs /dev
mkdir /dev/shm
for i in null random urandom zero; do
    touch /dev/$i
    mount --bind /tmp/min-dev/$i /dev/$i
done
for tree in "$PWD" "$HOME/.cache/rua-r18-v2"; do
    mount --bind "$tree" "$tree"
    mount -o remount,bind,ro "$tree"
done
exec .venv/bin/python -I -B research/r35b/xr_veto_probe.py --inner
"""


def isolate():
    if Path.cwd() != ROOT:
        raise RuntimeError("run from the repository root")
    occupied = subprocess.run(
        ["pgrep", "-x", "testbed.*|rl_sim_mujoco|go2_x5_ocs2_nod|mujoco|plant3.*"],
        stdout=subprocess.DEVNULL,
    )
    if occupied.returncode != 1:
        raise RuntimeError("legacy process or occupancy unknown")
    env = dict(
        PATH="/usr/bin:/usr/sbin:/bin",
        HOME=str(Path.home()),
        LANG="C.UTF-8",
        TMPDIR="/tmp",
        RUA_HOST_NET=os.readlink("/proc/self/ns/net"),
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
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
            INNER,
        ],
        env,
    )


def require(condition):
    if not condition:
        raise RuntimeError("probe invariant failed")


def run():
    require(
        os.readlink("/proc/self/ns/net") != os.environ["RUA_HOST_NET"]
        and socket.if_nameindex() == [(1, "lo")]
    )
    require(set(os.listdir("/dev")) == {"zero", "null", "shm", "random", "urandom"})
    require(all(os.statvfs(p).f_flag & os.ST_RDONLY for p in (ROOT, CACHE)))
    require(
        not any(
            k in os.environ
            for k in ("CHANNEL", "TOKEN", "ROS_MASTER_URI", "RUA_XR_PYTHON", "RUA_XR_ROOT")
        )
    )
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
    from research.r35b.xr import XRHost
    from rua.harness.receipts import Withdrawn

    calls = []
    sink = []

    def callback(raw):
        cid = int(struct.unpack("<12d", raw)[1])
        calls.append(cid)
        if cid == 1:
            raise Withdrawn("arm_busy")
        sink.append(cid)
        return True

    def packet(cid):
        return struct.pack("<12d", 1, cid, 1, 0, 0, 0.01, 0.5, 0, 0, 0, 0, 0)

    host = XRHost(callback)
    out = dict(
        kind="isolated_sdk_memory_only",
        plant_starts=0,
        physical_writes=0,
        probe_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        adapter_sha256=hashlib.sha256(Path(__file__).with_name("xr.py").read_bytes()).hexdigest(),
        callbacks=calls,
        memory_dispatches=sink,
        xr=host.evidence,
        passed=False,
    )
    try:
        with host:
            initial = host.owner
            try:
                host.submit(packet(1))
            except Withdrawn as exc:
                require(str(exc) == "arm_busy")
                out["local_veto"] = str(exc)
            else:
                raise RuntimeError("missing withdrawal")
            veto = host.evidence["requests"][-1]
            require(
                not veto["sent"]
                and veto["attempted"]
                and veto["terminal"] == "succeeded"
                and veto["completion"] == "withdrawn"
                and veto["correlated"]
                and not veto["err_code"]
                and not sink
            )
            require(host.submit(packet(2)) is True and host.owner == initial and sink == [2])
            out["fresh_id_same_owner"] = True
            host.revoke()
            try:
                host.submit(packet(3))
            except PermissionError as exc:
                require(str(exc) == "PERMISSION_DENIED" and host.denied and calls == [1, 2])
                out["denied_after_revoke"] = True
            else:
                raise RuntimeError("old owner accepted")
            host.reauthorize()
            require(host.owner != initial and host.submit(packet(4)) is True and sink == [2, 4])
            out["new_owner_accepted"] = True
        out["passed"] = True
    except Exception as exc:
        out["error_type"] = type(exc).__name__
        raise
    finally:
        print(json.dumps(out, allow_nan=False, indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--inner"]:
        run()
    elif not sys.argv[1:]:
        isolate()
    else:
        raise SystemExit("no arguments allowed")
