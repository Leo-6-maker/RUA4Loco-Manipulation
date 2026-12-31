"""One frozen cell per sealed island. The historical launcher is never executed."""

import csv
import hashlib
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import time
import traceback
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path

from rua.backends.go2x5_wire import SafetyStop, receive_frame
from rua.backends.system0 import System0Session
from rua.harness.mobile import MobileRequest
from rua.harness.receipts import OPS

from .example import deliver
from .judge import score
from .payload import audit
from .xr import XRHost

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "r34"
DIST = {
    "F1": ["CUBE_INIT 0.435 0.000 0.522"],
    "F2": [
        "CUBE_INIT 0.435 -0.112 0.522",
        "ON_EVENT release_b 460 64 WRENCH target_cube 0.0 1.32 0.0 0 0 0",
    ],
    "F8": ["CUBE_INIT 0.435 0.000 0.522", "ON_EVENT carry_walk_start 1250 300 GRIP_SLIP 0.044"],
}


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def dump(path, obj):
    with path.open("x") as f:
        json.dump(obj, f, indent=2, allow_nan=False, default=lambda x: x.item())


def provider(req):
    from policies34 import EqualSkillDecisionController

    public = {"arm": "H1", "duration_ticks": 4200, "slot_b_xy": list(req.goal_xy)}
    controller = EqualSkillDecisionController(public, 0)
    controller.max_recoveries = req.max_retries
    return controller


def prepare(run_id):
    if os.readlink("/proc/self/ns/net") == os.environ["RUA_HOST_NET"] or socket.if_nameindex() != [
        (1, "lo")
    ]:
        raise RuntimeError("isolation missing")
    if set(os.listdir("/dev")) != {"zero", "null", "shm", "random", "urandom"}:
        raise RuntimeError("devices")
    matrix = json.loads((HERE / "matrix.json").read_text())
    spec = next(row for row in matrix if row["run_id"] == run_id)
    out = Path(os.environ["RUA_R35B_OUTPUT_ROOT"])
    base = Path(os.environ["RUA_R34_ROOT"])
    sim = Path(os.environ["RUA_SIM_ROOT"])
    if (
        not out.is_absolute()
        or out.resolve() != out
        or any(
            out.is_relative_to(t.resolve())
            for t in (base, sim, HERE.parents[1], Path(os.environ["RUA_R33_ROOT"]))
        )
    ):
        raise ValueError("unsafe parent")
    build = base / "outputs/SYS0-R34/build"
    pins = json.loads((SRC / "results/build_sha.json").read_text())
    if pins != json.loads((build / "sha.json").read_text()):
        raise ValueError("asset manifest")
    for name, digest in pins.items():
        if sha(Path(name)) != digest:
            raise ValueError("frozen asset " + Path(name).name)
    assets = {Path(path).name: h for path, h in pins.items()}
    scene = base / "research/r34/scenes/scene_two_station.xml"
    exe = build / "testbed34"
    task = Path(os.environ["RUA_OCS2_TASK_INFO"])
    urdf = sim / "install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf"
    assets[scene.name] = sha(SRC / "scenes" / scene.name)
    for path in (exe, scene, task, urdf):
        if sha(path) != assets[path.name]:
            raise ValueError("asset binding")
    folder = out / run_id
    folder.mkdir()
    cache = folder / "cache"
    shutil.copytree(build.parent / "cache_template", cache)
    dist = folder / "disturbances.txt"
    dist.write_text("\n".join(DIST[spec["family"]]) + "\n")
    dump(
        folder / "inputs.json",
        dict(
            **spec,
            sha=os.environ["RUA_EXEC_SHA"],
            dirty=False,
            assets=assets,
            protocol=sha(HERE / "PROTOCOL.md"),
            judge=sha(HERE / "judge.py"),
            dist=sha(dist),
            cache={str(p.relative_to(cache)): sha(p) for p in cache.rglob("*") if p.is_file()},
        ),
    )
    return spec, folder, list(map(str, (exe, scene, task, cache, urdf, 0, 0, 4200, dist, 0.044)))


def reference(sock, controller, key, rows, decisions, sent):
    """Independent original synchronous policy loop, no public scheduling or XR."""
    sock.settimeout(60.0)
    while True:
        try:
            row = receive_frame(sock, 34)
        except EOFError:
            return
        except SafetyStop as exc:
            rows.append((exc.row, time.monotonic_ns()))
            controller.on_safety_stop(exc.row)
            return
        arrival = time.monotonic_ns()
        if not rows:
            sock.settimeout(8.0)
        rows.append((row, arrival))
        packet = controller.step(row)
        tick = int(row[0])
        decisions.append((tick, arrival, time.monotonic_ns(), controller.phase, packet))
        raw = struct.pack("<12d", *packet[:8], key, *packet[9:])
        ns = time.monotonic_ns()
        if sock.send(raw) != 96:
            raise OSError("short send")
        if packet[0]:
            sent[int(packet[1])] = dict(send_ns=ns, end_ns=time.monotonic_ns(), latest_tick=tick)


def save(folder, rows, decisions):
    with (folder / "feed.bin").open("xb") as f:
        for row, ns in rows:
            f.write(struct.pack("<52dQ", *row, ns))
    with (folder / "policy.bin").open("xb") as f, (folder / "decisions.csv").open("x") as d:
        writer = csv.writer(d)
        writer.writerow(["tick", "arrival_ns", "decision_ns", "phase"])
        for tick, ns, end, phase, packet in decisions:
            if packet[8]:
                raise ValueError("secret in proposal")
            writer.writerow([tick, ns, end, phase])
            f.write(struct.pack("<12d", *packet))


def original_receipts(decisions, apps):
    rec = []
    by_id = {a["id"]: a for a in apps}
    for tick, _, _, _, p in decisions:
        if not p[0]:
            continue
        cid = int(p[1])
        op = OPS[int(p[0])]
        a = by_id.pop(cid, None)
        ok = bool(
            a
            and a["accepted"]
            and a["event"] == op
            and a["epoch"] == int(p[2]) + int(op in ("cancel", "release"))
        )
        rec.append(
            dict(
                request=cid,
                op=op,
                tick=tick,
                epoch=int(p[2]),
                received=ok,
                owner="reference",
                state="sent",
                digest=hashlib.sha256(json.dumps(list(map(float, p))).encode()).hexdigest(),
                application=a,
            )
        )
    return rec, list(by_id)


def cancel_at(tick, phase, carry):
    return tick >= 1050 and phase == "WALK_EXEC" and carry


def main(run_id):
    sys.path.insert(0, str(SRC))
    spec, folder, cmd = prepare(run_id)
    raw = spec["transport"] == "reference"
    key = secrets.randbelow(2**27) + 1
    sock, plant = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    env = dict(
        os.environ,
        R34_ISLAND="1",
        CHANNEL=str(plant.fileno()),
        TOKEN=str(key),
        OCS2_CODEGEN_DIR=str(folder / "cache"),
        ASYNC_REALTIME=str(int(spec["async_rt"])),
    )
    req = MobileRequest(run_id)
    session = (
        None
        if raw
        else System0Session(sock, key, folder, async_rt=spec["async_rt"], delay_ms=spec["delay_ms"])
    )
    host = XRHost(session.dispatch_callback) if spec["transport"] == "xr" else None
    if session:
        session.host = host
    rows, decisions, sent = ([], [], {}) if raw else (session.rows, session.decisions, session.sent)
    proc = task = None
    ctrl = provider(req) if raw else None
    rc = None
    result = {"run_id": run_id, "errors": []}
    try:
        with host or nullcontext(), (folder / "plant.log").open("xb") as log:
            proc = subprocess.Popen(
                cmd,
                cwd=folder,
                env=env,
                pass_fds=[plant.fileno()],
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            plant.close()
            if raw:
                reference(sock, ctrl, key, rows, decisions, sent)
            else:
                task = deliver(
                    run_id, session, provider, cancel_when=cancel_at if spec["revoke"] else None
                )
                ctrl = task.policy
                result.update(online=asdict(task.query()), trace=task.trace)
    except Exception as exc:
        result["errors"].append(type(exc).__name__)
        traceback.print_exc()
    finally:
        plant.close()
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        sock.close()
        if proc:
            try:
                rc = proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                result["errors"].append("child_stop_timeout")
                proc.kill()
                rc = proc.wait()
        if session and session.thread:
            session.thread.join(2)
        save(folder, rows, decisions)
        result.update(
            started=proc is not None,
            exit_code=rc,
            sent=sent,
            feed=len(rows),
            decisions=len(decisions),
            revocation=session.revocation if session else {},
            xr=host.evidence if host else {},
        )
    try:
        # Score without task labels, route metadata, policy claims or XR receipts.
        verdict = score(folder, req.goal_xy)
        apps = verdict["applications"]
        result["score"] = verdict
        ledger, extra = (
            original_receipts(decisions, apps) if raw else session.journal.reconcile(apps)
        )
        requests = host.evidence["requests"] if host else []
        ids = [e["request"] for e in ledger]
        transport_ok = not host or (
            [
                r["cid"]
                for r in requests
                if r["sent"]
                and not r["err_code"]
                and r["terminal"] == "succeeded"
                and r["correlated"]
            ]
            == ids
            and len(requests) == len(ids) + int(spec["revoke"])
        )
        result["payload_ok"] = audit(folder, decisions)
        ok = bool(
            ids
            and not extra
            and ids == list(sent)
            and len(ids) == len(apps)
            and transport_ok
            and result["payload_ok"]
            and all(
                r["state"] == "sent"
                and r["received"]
                and r["application"]["level"] in ("drive", "inferred")
                for r in ledger
            )
        )
        result.update(ledger=ledger, extra=extra, receipts_ok=ok)
        if task:
            if task.query().reason == "eof_pending_evidence" or verdict["safety_stop"] or rc == 2:
                task.reconcile(exit_code=rc, score=verdict, receipts_ok=ok)
            result["task"] = asdict(task.query())
    except Exception as exc:
        result["errors"].append(type(exc).__name__)
        traceback.print_exc()
    finally:
        if ctrl:
            result["agent"] = ctrl.summary()
        if session:
            session.close()
        dump(folder / "result.json", result)
        files = {p.name: sha(p) for p in sorted(folder.iterdir()) if p.is_file()}
        dump(folder / "hashes.json", files)
    print(
        run_id,
        rc,
        result.get("task", {}),
        result.get("score", {}).get("at42"),
        result.get("receipts_ok"),
        result["errors"],
    )
    return int(bool(result["errors"]) or rc != 0 or not result.get("receipts_ok"))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
