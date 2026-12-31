"""Real XR through the sole public writer. Synthetic feedback, no plant or outcome."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
from research.r35b import b13_evidence  # noqa: E402
from research.r35b import xr_veto_probe as sandbox  # noqa: E402
from research.r35b.b2.intake import load, require, same, sha  # noqa: E402
from research.r36_joint.launch import _ready  # noqa: E402
from research.r36_joint.lock import plugin  # noqa: E402
from research.r36_joint.tapes import group, tape  # noqa: E402
from research.r36b.evidence import archive, durable  # noqa: E402
from research.r36b.g1.environment import _blas  # noqa: E402
from research.r36b.g1.loop import episode, isolated, timestamps  # noqa: E402
from research.r36b.g1.port import public_xr  # noqa: E402
from research.r36b.g1.replay import replay  # noqa: E402
from research.r36b.loopback import feed  # noqa: E402
from research.r36b.vision import VisionStream  # noqa: E402

EXTRA = ("extended", "stall", "arm", "base", "hold", "late_arm", "neutral")


class Sink:
    """Check every received byte, publish packet hashes only, no credential."""

    def __init__(self, sock, session):
        self.sock = sock
        self.session = session
        self.wire = {}

    def recv(self, n):
        data = self.sock.recv(n)
        p = self.session.decisions[-1][4]
        cid = int(p[1])
        require(cid not in self.wire and data == self.session._pack(p), "wrong wire packet")
        self.wire[cid] = sha(data[:64] + bytes(8) + data[72:])
        return data

    def sendall(self, data):
        self.sock.sendall(data)

    def shutdown(self, direction):
        self.sock.shutdown(direction)


def inputs(cell, name, peer):
    for row in timestamps(cell, tape(name)):
        if name == "stall":
            if row[6]:
                require(int(row[6]) in peer.wire, "unobserved command echo")
            # Synthetic active ID. Timestamp at source publication, after sink
            # receipt. No ACK, actuator effect, or plant acceptance is inferred.
            row = (*row[:3], float(time.monotonic_ns()), *row[4:])
        yield row


def extended(cell, name):
    h = plugin(cell)
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d) / cell["run_id"]
        folder.mkdir()
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        b.settimeout(5)
        run = public_xr(cell, a, 17, folder, h2=h)
        peer = Sink(b, run.s)
        try:
            with ThreadPoolExecutor(1) as pool:
                future = pool.submit(run.run)
                try:
                    _ready(run, future)
                    packets = feed(run.s, peer, inputs(cell, name, peer))
                    online = future.result(timeout=10)
                finally:
                    b.close()
            run.s.thread.join(2)
            audit = run.audit()
            result = replay(cell, run.s, audit, h2=h)
            archive(run)
            saved = load(folder / "record.json")
            restored = b13_evidence.restore(folder, saved)
            durable(folder, restored)
            require(same(result, replay(cell, restored, saved, h2=h)), "durable replay mismatch")
            require(
                online.reason == "eof_pending_evidence"
                and not online.verified
                and packets == list(run.s.sent) == list(peer.wire)
                and packets,
                "wire or terminal mismatch",
            )
            require(
                len(packets) == len(audit["xr"]["requests"])
                and all(
                    peer.wire[r["cid"]] == r["payload_sha256"] and r["sent"] and r["correlated"]
                    for r in audit["xr"]["requests"]
                ),
                "XR request or sink mismatch",
            )
            return dict(
                scenario=name,
                policy=cell["policy"],
                scheduler=cell["scheduler"],
                arm=cell["arm"],
                delay_ms=cell["delay_ms"],
                block=cell["block_id"],
                fixture=False,
                durable_replay=True,
                terminal=online.reason,
                policy_identity=audit["binding"]["policy"],
                feedback=[row for row, ns in run.s.rows],
                vision=[x["row_sha256"] for x in audit["vision"]],
                proposals=[x["proposal"] for x in audit["proposals"]],
                choices=audit["choices"],
                sink=packets,
                received_sha256=peer.wire,
                xr_revision=audit["xr"]["upstream"]["revision_claim"],
                xr=[
                    {
                        k: r[k]
                        for k in (
                            "cid",
                            "attempted",
                            "sent",
                            "terminal",
                            "completion",
                            "correlated",
                            "payload_sha256",
                        )
                    }
                    for r in audit["xr"]["requests"]
                ],
                checked=result,
                gate_sha256=audit["gate_sha256"],
                gates=[
                    {
                        k: g[k]
                        for k in (
                            "cid",
                            "op",
                            "epoch",
                            "proposal_tick",
                            "latest_tick",
                            "visible_ns",
                            "gate_ns",
                            "sensor_age_ms",
                            "latest_wall_age_ms",
                            "prior_id",
                            "prior_seen",
                            "arm_busy",
                            "r0",
                            "r1",
                            "reason",
                            "state",
                            "wait_start_ns",
                            "wait_end_ns",
                        )
                    }
                    for g in run.s.checks.values()
                ],
            )
        finally:
            run.s.close()
            b.close()


def sequence(d):
    return [(p["tick"], p["packet"]) for p in d["proposals"] if p and p["cid"]]


def compare(a, b):
    """Actual nonempty candidate payload/tick, not the reason or action name."""
    for x, y in zip(a["feedback"], b["feedback"], strict=True):
        require(
            x[:3] + x[4:] == y[:3] + y[4:] and (a["scenario"] == "stall" or x[3] == y[3]),
            "unmatched synthetic input",
        )
    left, right = sequence(a), sequence(b)
    for d, seq in ((a, left), (b, right)):
        require([int(p[1]) for t, p in seq] == d["sink"], "proposal did not reach sink")
    for i in range(max(len(left), len(right))):
        lft = left[i] if i < len(left) else None
        rgt = right[i] if i < len(right) else None
        if lft != rgt:
            return dict(common=i, H1=lft, H2=rgt)
    return None


def baseline(name, cells, arms):
    data = {arm: episode(cells[arm], name, h2=plugin(cells[arm])) for arm in arms}
    for key, item in data.items():
        rows = [
            list(r) for r in timestamps(cells[key], tape("start" if name == "revoke" else name))
        ]
        if name == "race":
            rows[3][7] = 1.0
        elif name == "revoke":
            rows[3][5] = 2.0
        vision = VisionStream(cells[key]["vision_seed"])
        require(
            [vision.push(r, int(r[3])).audit()["row_sha256"] for r in rows] == item["vision"],
            "synthetic input reconstruction",
        )
        item["feedback"] = rows
    if name == "revoke":
        return data
    n = 3 if name == "race" else None
    for a, b in (("00", "01"), ("10", "11")):
        left, right = data[a], data[b]
        for k in ("vision", "proposals"):
            require(left[k][:n] == right[k][:n], "scheduler affected common prefix")
        if name == "race":
            require(
                left["sink"] == [1001, 1002]
                and right["sink"] == [1001]
                and right["checked"]["rollbacks"] == [1002],
                "missing busy veto",
            )
    require(all(v["vision"] == data["00"]["vision"] for v in data.values()), "observation mismatch")
    if name == "start":
        require(
            data["S"]["proposals"][0]["packet"][0] == 0
            and data["S"]["proposals"][1]["packet"][0] == 5
            and data["00"]["proposals"][0]["packet"][0] == 3,
            "baseline inactive",
        )
    if name == "D2":
        require(
            all(
                bool(v["checked"]["release_proposals"]) == (v["policy"] != "H2")
                for v in data.values()
            ),
            "release contrast",
        )
    return data


def main():
    isolated()
    out = dict(
        physical_starts=0,
        mode="isolated SDK, synthetic feedback, no physical or execution success",
        blas=_blas(),
        sessions=[],
        first_nonempty_difference={},
    )
    for delay in (0, 40):
        cells = group(delay)
        out["sessions"].extend(baseline("start", cells, cells).values())
    for name, arms in (("D2", cells), ("race", ("00", "01", "10", "11")), ("revoke", ("01", "11"))):
        out["sessions"].extend(baseline(name, cells, arms).values())
    for name in EXTRA:
        a, b = [extended(cells[k], name) for k in ("00", "10")]
        delta = compare(a, b)
        out["first_nonempty_difference"][name] = delta
        require(
            bool(delta) == (name in ("stall", "late_arm", "extended")),
            "unpredicted difference " + name,
        )
        out["sessions"].extend([a, b])
    require(len(out["sessions"]) == 35, "incomplete")
    print(json.dumps(out, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    if sys.argv[1:] == ["--memory-only"]:
        main()
    elif sys.argv[1:] in ([], ["--portable-cpu"]):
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
        script = prefix + "exec .venv/bin/python -I -B research/r36_joint/sdk.py --memory-only"
        os.execvpe(
            "flock",
            [
                "flock",
                "-w",
                "300",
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
                **({"OPENBLAS_CORETYPE": "Nehalem"} if sys.argv[1:] else {}),
            ),
        )
    else:
        raise SystemExit("no arguments allowed")
