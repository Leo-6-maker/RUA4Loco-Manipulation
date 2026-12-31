"""R37 memory-only public SDK exercise, no simulation or actuator endpoint."""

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

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
from research.r35b import b13_evidence  # noqa: E402
from research.r35b import xr_veto_probe as sandbox  # noqa: E402
from research.r35b.b2.intake import load, require, same  # noqa: E402
from research.r36_joint.launch import _ready  # noqa: E402
from research.r36_joint.sdk import Sink  # noqa: E402
from research.r36_joint.tapes import tape  # noqa: E402
from research.r36b.evidence import archive, durable  # noqa: E402
from research.r36b.g1.loop import isolated, timestamps  # noqa: E402
from research.r36b.loopback import feed  # noqa: E402
from research.r37.design import matrix  # noqa: E402
from research.r37.records import digest  # noqa: E402
from research.r37.replay import replay  # noqa: E402
from research.r37.runtime import Execution  # noqa: E402


class Peer(Sink):
    def __init__(self, sock, session, mode, cell):
        super().__init__(sock, session)
        self.mode = mode
        self.cell = cell

    def shutdown(self, direction):
        if self.mode == "alarm":
            # A different 2 ms step in the last 10 ms decision interval.
            last = list(self.session.rows[-1][0])
            last[1] = last[2] = (self.cell["origin_step"] + 5 * int(last[0]) + 2) / 500
            last[3] = float(time.monotonic_ns())
            last[6] = float(
                next(
                    (
                        int(p[1])
                        for *_, p in reversed(self.session.decisions)
                        if p[0] in (1, 2, 5) and int(p[1]) in self.wire
                    ),
                    0,
                )
            )
            last[7:28] = [0.0] * 21
            last[30:] = [0.0] * 22
            last[29] = 1.0
            self.sendall(struct.pack("<52d", *last))
        super().shutdown(direction)


def stimuli(cell, peer, mode):
    """Synthetic pose jumps, never imply a plant selection or physical success."""
    template = "stall" if mode == "plateau" else "start"
    for i, raw in enumerate(timestamps(cell, tape(template))):
        r = list(raw)
        if mode == "plateau":
            # Initial busy follows the previously observed arm command. All
            # active IDs must have actually reached this in-memory receiver.
            if i >= 53:
                previous = [
                    int(p[1])
                    for *_, p in peer.session.decisions
                    if p[0] == 1 and int(p[1]) in peer.wire
                ]
                if previous:
                    r[6] = float(previous[-1])
                    r[7] = float(i < 98)
                else:
                    r[6:8] = (0.0, 0.0)
                if i > 98:
                    break
            r[3] = float(time.monotonic_ns())
        if mode == "revoke" and i == 3:
            r[5] = 2.0
        yield tuple(r)


def session(cell, mode, *, source=stimuli):
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d) / cell["run_id"]
        folder.mkdir()
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        b.settimeout(5)
        run = Execution(cell, a, 17, folder)
        peer = Peer(b, run.s, mode, cell)
        try:
            with ThreadPoolExecutor(1) as pool:
                future = pool.submit(
                    run.run, cancel_when=(lambda t, *_: t == 2) if mode == "revoke" else None
                )
                try:
                    _ready(run, future)
                    stimulus = source(cell, peer, mode)
                    packets = feed(
                        run.s, peer, tuple(stimulus) if mode == "race" else stimulus, mode == "race"
                    )
                    online = future.result(timeout=10)
                finally:
                    b.close()
            run.s.thread.join(2)
            audit = run.audit()
            result = replay(cell, run.s, audit)
            archive(run)
            saved = load(folder / "record.json")
            restored = b13_evidence.restore(folder, saved)
            durable(folder, restored)
            require(same(result, replay(cell, restored, saved)), "durable replay mismatch")
            require(
                online.reason == ("plant_stop" if mode == "alarm" else "eof_pending_evidence")
                and not online.verified
                and packets == list(run.s.sent) == list(peer.wire)
                and packets,
                "wire or terminal mismatch",
            )
            requests = audit["xr"]["requests"]
            sent = [r for r in requests if r["sent"]]
            require(
                len(packets) == len(sent)
                and all(
                    peer.wire[r["cid"]] == r["payload_sha256"] and r["correlated"] for r in sent
                ),
                "uncorrelated RPC",
            )
            rejected = []
            bnd = saved["binding"]

            def invalid(**change):
                return dict(saved, binding=dict(bnd, **change))

            for name, case in {
                "session": invalid(session_id="foreign"),
                "task": invalid(task_id="foreign"),
                "assignment": invalid(assignment_sha256="changed"),
                "owner": invalid(owner="unknown"),
                "strategy": invalid(policy=dict(bnd["policy"], progress={})),
                "request": invalid(request=dict(bnd["request"], goal_xy=[0.425, 0.74])),
                "clock": dict(saved, clock_hash="altered"),
                "proposal": dict(saved, proposals=saved["proposals"][1:]),
                "successful_stop": dict(
                    saved, online=dict(saved["online"], status="verified", effect_verified=True)
                ),
                "counterfeit": dict(saved, terminal=dict(saved["terminal"], kind="unbound")),
            }.items():
                try:
                    replay(cell, restored, case)
                except ValueError:
                    rejected.append(name)
            require(len(rejected) == 10, "bad binding accepted")
            revoke = run.s.revocation
            if mode == "revoke":
                require(
                    revoke["denied_id"] == 1002
                    and revoke["denial"] == "PERMISSION_DENIED"
                    and revoke["old_owner"] != revoke["new_owner"]
                    and packets == [1001, 1003, 1004]
                    and run.s.checks[1003]["op"] == 2
                    and run.s.checks[1004]["op"] == 4,
                    "authority",
                )
            if mode == "race":
                require(
                    packets == [1001]
                    and result["rollbacks"] == [1002]
                    and run.s.withdrawn[1002]["reason"] == "arm_busy",
                    "missing veto",
                )
            return dict(
                mode=mode,
                **(
                    {"repeat": audit["repeat"], "shadow": audit["shadow"]}
                    if "repeat" in audit
                    else {}
                ),
                arm=cell["arm"],
                delay_ms=cell["delay_ms"],
                run_id=cell["run_id"],
                session_sha256=digest(run.s.session_id),
                upstream=digest(audit["xr"]["upstream"]),
                revision=audit["xr"]["upstream"]["revision_claim"],
                strategy=bnd["policy"],
                proposals=digest([(x["tick"], x["packet"]) for x in audit["proposals"]]),
                frames=len(audit["vision"]),
                source_ticks=digest([x["source_tick"] for x in audit["vision"]]),
                wire=peer.wire,
                received=packets,
                gate_sha256=audit["gate_sha256"],
                book=digest(saved["ledger"]),
                terminal=audit["terminal"]["kind"],
                denied=revoke.get("denial") if revoke else None,
                rejected=rejected,
                withdrawals=result["rollbacks"],
                choices=[(c["tick"], c["action"], c["confirmed"]) for c in audit["choices"]],
                arbitration=[
                    {
                        k: g[k]
                        for k in (
                            "cid",
                            "state",
                            "reason",
                            "proposal_tick",
                            "latest_tick",
                            "op",
                            "wait_start_ns",
                            "wait_end_ns",
                            "sensor_age_ms",
                            "latest_wall_age_ms",
                            "r1",
                            "authorized",
                        )
                    }
                    for g in run.s.checks.values()
                ],
                receipts=[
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
                    for r in requests
                ],
            )
        finally:
            run.s.close()
            b.close()


def main():
    isolated()
    cells = matrix("D")
    sessions = []
    for block in ("D01", "D04"):
        group = [c for c in cells if c["block_id"] == block]
        results = [session(c, "plateau") for c in group]
        require(
            len(results) == 4 and len({x["source_ticks"] for x in results}) == 1, "input difference"
        )
        sessions.extend(results)
    for name in ("race", "revoke", "alarm"):
        sessions.append(session(group[1], name))
    require(len({x["session_sha256"] for x in sessions}) == 11, "reused XR session")
    print(
        json.dumps(
            dict(mode="synthetic feedback, real SDK, memory sink", sessions=sessions),
            sort_keys=True,
            allow_nan=False,
        )
    )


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
        script = prefix + "exec .venv/bin/python -I -B research/r37/sdk.py --memory-only"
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
            ),
        )
    else:
        raise SystemExit("no arguments allowed")
