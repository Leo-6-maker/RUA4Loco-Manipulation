"""Real public XR, synthetic sensor tape, memory sink only. Never starts a plant."""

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
from research.r35b.b2.intake import (  # noqa: E402
    load,
    require,  # noqa: E402
    same,
)
from research.r36b.allocation import allocations  # noqa: E402
from research.r36b.evidence import archive, durable  # noqa: E402
from research.r36b.policy import borderline_frames, fixture  # noqa: E402
from research.r36b.replay import replay  # noqa: E402
from research.r36b.runtime import public_xr  # noqa: E402


def placement_tape():
    """Deliberately discontinuous selected poses. No integration or physical labels."""
    for t in range(57):
        r = list(borderline_frames()[0])
        r[:4] = [float(t), 1 + t * 0.01, 1 + t * 0.01, float(1_000_000_000 + t * 10_000_000)]
        r[30:33] = (0.435, 0, 0.522)
        r[8:11] = (0.435, 0, 0.610 if t <= 2 else 0.531)
        if t >= 5:
            r[24:26] = (0.018, 0.018)
            r[44] = 1.0
        if t >= 40:
            r[32] = 0.60
        if t >= 46:
            r[8:11] = (0.435, 0, 0.625)
        if t >= 47:
            r[15:17] = (-0.075 if t < 49 else 0.01, 0 if t < 48 else 0.9)
        if t >= 48:
            r[30:33] = (0.425, 0.9, 0.60)
            r[8:11] = (0.425, 0.9, 0.61 if t < 52 else 0.530)
        yield tuple(r)


def feed(s, peer, frames, race=False):
    # Emit a fixed synchronous CPU fixture against the asynchronous drain.
    # No command is fed back as plant selection, busy rejection or success.
    packets = []
    for n, frame in enumerate(frames):
        if race and n == 3:
            continue
        peer.sendall(struct.pack("<52d", *frame))
        if race and n == 2:
            limit = time.monotonic() + 3
            while len(s.decisions) < 3 and time.monotonic() < limit:
                time.sleep(0.0005)
            require(len(s.decisions) == 3 and s.decisions[-1][4][0] == 1, "no competing proposal")
            newer = list(frames[3])
            newer[7] = 1.0
            peer.sendall(struct.pack("<52d", *newer))
        stop = time.monotonic() + 4
        while True:
            if len(s.decisions) > n:
                row = s.decisions[n]
                if not row[4][0] or int(row[4][1]) in s.sent or int(row[4][1]) in s.withdrawn:
                    break
            require(time.monotonic() < stop, "CPU decision missing")
            time.sleep(0.001)
        if row[4][0] and int(row[4][1]) in s.sent:
            raw = struct.unpack("<12d", peer.recv(96))
            packets.append(int(raw[1]))
    if race:
        stop = time.monotonic() + 3
        while len(s.decisions) < 4 and time.monotonic() < stop:
            time.sleep(0.001)
        require(len(s.decisions) == 4, "unconsumed feedback")
    peer.shutdown(socket.SHUT_WR)
    return packets


def episode(cell, scenario="start"):
    h2 = fixture() if cell["policy"] == "H2" else None
    with tempfile.TemporaryDirectory() as d:
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        b.settimeout(5)
        directory = Path(d) / cell["run_id"]
        directory.mkdir()
        run = public_xr(cell, a, 17, directory, h2=h2)
        try:
            with ThreadPoolExecutor(1) as pool:
                tape = tuple(placement_tape()) if scenario == "D2" else borderline_frames()
                pending = pool.submit(feed, run.s, b, tape, scenario == "race")
                online = run.run()
                packets = pending.result()
            run.s.thread.join(2)
            audit = run.audit()
            result = replay(cell, run.s, audit, h2=h2)
            archive(run)
            saved = load(directory / "record.json")
            restored = b13_evidence.restore(directory, saved)
            durable(directory, restored)
            require(same(result, replay(cell, restored, saved, h2=h2)), "durable replay mismatch")
            caught = []
            for name in ("origin_step", "task_id", "scheduler"):
                wrong = dict(saved, binding=dict(saved["binding"], **{name: "invalid"}))
                try:
                    replay(cell, restored, wrong, h2=h2)
                except ValueError:
                    caught.append(name)
            mutations = {
                "wrong_target": dict(
                    saved,
                    binding=dict(
                        saved["binding"],
                        request=dict(saved["binding"]["request"], goal_xy=[0.425, 0.74]),
                    ),
                ),
                "wrong_policy": dict(
                    saved,
                    binding=dict(
                        saved["binding"], policy=dict(saved["binding"]["policy"], kind="other")
                    ),
                ),
                "early_claim": dict(saved, online=dict(saved["online"], claim_tick=1)),
                "phantom_success": dict(
                    saved, online=dict(saved["online"], status="verified", effect_verified=True)
                ),
                "vision_timestamp": dict(
                    saved, vision=[dict(saved["vision"][0], source_tick=99), *saved["vision"][1:]]
                ),
                "deleted_proposal": dict(saved, proposals=saved["proposals"][:-1]),
            }
            for name, wrong in mutations.items():
                try:
                    replay(cell, restored, wrong, h2=h2)
                except ValueError:
                    caught.append(name)
            require(len(caught) == 3 + len(mutations), "cross-bound record")
            require(
                online.reason == "eof_pending_evidence" and not online.verified, "unearned credit"
            )
            require(packets == list(run.s.sent) and bool(packets), "sink mismatch")
            proposals = audit["proposals"]
            return dict(
                scenario=scenario,
                rejected_mutations=caught,
                durable_replay=True,
                arm=cell["arm"],
                scheduler=cell["scheduler"],
                policy=cell["policy"],
                delay_ms=cell["delay_ms"],
                block=cell["block_id"],
                fixture=bool(h2),
                policy_identity=audit["binding"]["policy"],
                vision=[x["row_sha256"] for x in audit["vision"]],
                proposals=[x["proposal"] for x in proposals],
                sink=packets,
                terminal=online.reason,
                checked=result,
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
    # Select metadata only. Use one F1 allocation at each delay, no environment scripts.
    out = dict(physical_starts=0, mode="CPU synthetic feedback only; no task acceptance", cells=[])
    out["requested_blas_core"] = os.environ.get("OPENBLAS_CORETYPE")
    for delay in (0, 40):
        block = next(
            c["block_id"] for c in cells if c["template"] == "F1" and c["delay_ms"] == delay
        )
        data = {c["arm"]: episode(c) for c in cells if c["block_id"] == block}
        require(
            len(data) == 5 and all(d["vision"] == data["S"]["vision"] for d in data.values()),
            "sensor mismatch",
        )
        for left, right in [("00", "01"), ("10", "11")]:
            require(
                data[left]["proposals"] == data[right]["proposals"],
                "scheduler changed proposal on common prefix",
            )
        require(
            data["S"]["proposals"][0]["packet"][0] == 0
            and data["S"]["proposals"][1]["packet"][0] == 5
            and data["00"]["proposals"][0]["packet"][0] == 3,
            "inactive strategy",
        )
        out["cells"].extend(data.values())
    cross = {c["arm"]: episode(c, "D2") for c in cells if c["block_id"] == block}
    for left, right in (("00", "01"), ("10", "11")):
        require(cross[left]["proposals"] == cross[right]["proposals"], "D2 first difference")
    require(all(x["checked"]["release_proposals"] for x in cross.values()), "missing D2 release")
    require(
        cross["10"]["checked"]["release_proposals"][0]
        == cross["00"]["checked"]["release_proposals"][0] + 1,
        "fixture not distinct",
    )
    out["placement"] = [
        {**d, "vision": d["vision"][-7:], "proposals": d["proposals"][-7:]} for d in cross.values()
    ]
    race = {
        c["arm"]: episode(c, "race")
        for c in cells
        if c["block_id"] == block and c["arm"] in ("00", "01")
    }
    require(
        race["00"]["proposals"][:3] == race["01"]["proposals"][:3]
        and race["00"]["sink"] == [1001, 1002]
        and race["01"]["sink"] == [1001]
        and race["01"]["checked"]["rollbacks"] == [1002],
        "write arbitration",
    )
    out["race"] = list(race.values())
    print(json.dumps(out, sort_keys=True, indent=2, allow_nan=False))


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
        script = prefix + "exec .venv/bin/python -I -B research/r36b/loopback.py --memory-only"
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
                # Optional reference kernel for this synthetic CPU probe only.
                **({"OPENBLAS_CORETYPE": "Nehalem"} if sys.argv[1:] else {}),
            ),
        )
    else:
        raise SystemExit("no arguments allowed")
