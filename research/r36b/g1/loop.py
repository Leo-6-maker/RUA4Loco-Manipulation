"""Real public XR, synthetic sensor tape, memory sink only. Never starts a plant."""

import json
import os
import socket
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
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
from research.r36b.g1.port import public_xr  # noqa: E402
from research.r36b.g1.replay import replay  # noqa: E402
from research.r36b.loopback import feed, placement_tape  # noqa: E402
from research.r36b.policy import borderline_frames  # noqa: E402


def timestamps(cell, tape):
    for frame in tape:
        row = list(frame)
        row[1] = row[2] = (cell["origin_step"] + 5 * int(frame[0])) * 0.002
        yield tuple(row)


def episode(cell, scenario="start", *, h2=None, frames=None):
    require(not h2 or not h2.fixture, "no H2 substitutes")
    with tempfile.TemporaryDirectory() as d:
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        b.settimeout(5)
        directory = Path(d) / cell["run_id"]
        directory.mkdir()
        run = public_xr(cell, a, 17, directory, h2=h2)
        try:
            with ThreadPoolExecutor(1) as pool:
                tape = tuple(placement_tape()) if scenario == "D2" else borderline_frames()
                tape = tuple(timestamps(cell, tape if frames is None else frames))
                if scenario == "revoke":
                    # This supplied feedback is synthetic. Only the two owner identities,
                    # permission denial and order of actual socket writes are under test.
                    tape = (*tape[:3], (*tape[3][:5], 2.0, *tape[3][6:]))
                pending = pool.submit(feed, run.s, b, tape, scenario == "race")
                online = run.run(
                    cancel_when=(lambda t, *_: t == 2) if scenario == "revoke" else None
                )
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
                "changed_history": dict(saved, clock_hash="0" * 64),
                "changed_choice": dict(saved, choices=[{}]),
                "altered_terminal": dict(saved, online=dict(saved["online"], reason="fake")),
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
            revoke = run.s.revocation
            if scenario == "revoke":
                require(
                    revoke["denied_id"] == 1002
                    and revoke["denial"] == "PERMISSION_DENIED"
                    and revoke["old_owner"] != revoke["new_owner"]
                    and packets == [1001, 1003, 1004]
                    and run.s.checks[1003]["op"] == 2
                    and run.s.checks[1004]["op"] == 4,
                    "old authority or invalid stop",
                )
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
                fixture=False,
                choices=audit["choices"],
                revoked=dict(
                    denied=revoke["denied_id"],
                    denial=revoke["denial"],
                    distinct_owner=revoke["old_owner"] != revoke["new_owner"],
                    prior=revoke["prior_ids"],
                )
                if revoke
                else None,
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


def isolated():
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


def main():
    isolated()
    cells = [c for c in allocations() if c["policy"] != "H2"]
    # Select metadata only. Use one F1 allocation at each delay, no environment scripts.
    out = dict(physical_starts=0, mode="CPU synthetic feedback only; no task acceptance", cells=[])
    out["requested_blas_core"] = os.environ.get("OPENBLAS_CORETYPE")
    for delay in (0, 40):
        block = next(
            c["block_id"] for c in cells if c["template"] == "F1" and c["delay_ms"] == delay
        )
        data = {c["arm"]: episode(c) for c in cells if c["block_id"] == block}
        require(
            len(data) == 3 and all(d["vision"] == data["S"]["vision"] for d in data.values()),
            "sensor mismatch",
        )
        for left, right in [("00", "01")]:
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
    for left, right in (("00", "01"),):
        require(cross[left]["proposals"] == cross[right]["proposals"], "D2 first difference")
    require(all(x["checked"]["release_proposals"] for x in cross.values()), "missing D2 release")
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
    out["revoke"] = [
        episode(c, "revoke") for c in cells if c["block_id"] == block and c["arm"] == "01"
    ]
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
        script = prefix + "exec .venv/bin/python -I -B research/r36b/g1/loop.py --memory-only"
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
                # Optional reference kernel for this synthetic CPU probe only.
                **({"OPENBLAS_CORETYPE": "Nehalem"} if sys.argv[1:] else {}),
            ),
        )
    else:
        raise SystemExit("no arguments allowed")
