"""Study II (SYS0-R32): Direct vs Real XR-Harness Hosted on Frozen Go2-X5 Physics.

Runs inside /home/leon/.cache/rua-r18-v2/xrenv/bin/python (Python 3.12 + grpcio + upstream XR-Harness)
with zero numpy dependency, talking directly to compiled frozen Go2-X5 testbed32 over SOCK_SEQPACKET.

Tests ALL 6 required Study X dimensions:
  X1: Paired 3D 2-stage handoff (Direct vs real XR-Hosted) -> bit-exact physical equivalence + gRPC latency
  X2: Paired silent no-successor handoff (Direct vs real XR-Hosted)
  X3: Upstream lifecycle conflict proof (release_on_completion=True triggers _stop_backend after 1st move)
  X4: Real gRPC idempotent same-ID retry (no duplicate motion) & same-ID conflicting payload (ALREADY_EXISTS)
  X5: Real gRPC mid-flight cancel + epoch increment + stale-epoch packet rejection (wrong_generation) + redirect
  X6: Real gRPC revoke_worker + stale worker rejection + fresh worker same-geometry re-auth + post-HOLD check
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import math
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path("/home/leon/projects/rua-sys0-r32-harness")
XR_ROOT = Path("/home/leon/.cache/rua-r18-v2/xr")
OUT_DIR = ROOT / "outputs/SYS0-R32/xr_r32"
EXE = ROOT / "outputs/SYS0-R32/build/testbed32"
BUILD_SHA = ROOT / "outputs/SYS0-R32/build/sha.json"
BENCH = Path(
    "/home/leon/projects/rua-native-sys0/outputs/SYS0/bench/20261221T121836.539464Z_696f35ec"
)
SCENE_EMPTY = BENCH / "scene.xml"
TASK = Path.home() / ".cache/rua-e003-r2/share/go2_x5_ocs2/config/task_floating.info"
URDF = Path(
    "/home/leon/projects/wbc_mujoco_minimal/install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf"
)
PRECOMP_CACHE = ROOT / "outputs/SYS0-R32/probes/probeA_3d/cache"

CMD_STRUCT = struct.Struct("<11d")
FEED_STRUCT = struct.Struct("<38d")
GAIN_XYZ = (4.2, 3.6, 1.45)

_P = XR_ROOT / "xr-cerebellum/cerebellum"
sys.path[:0] = [str(XR_ROOT / "rap-runtime/src"), str(_P / "platform"), str(_P / "robot/src")]

import grpc  # noqa: E402
from cerebellum_robot import gateway_pb2 as ipc  # noqa: E402
from cerebellum_robot import gateway_pb2_grpc as rpc  # noqa: E402
from cerebellum_robot.rap_bindings import declaration_bindings  # noqa: E402
from execution.gateway import Gateway  # noqa: E402
from execution.ipc import Server  # noqa: E402
from rap.adapters.mock import MockAdapter  # noqa: E402
from rap.client import Client  # noqa: E402
from rap.model import dictionary, object_schema  # noqa: E402
from rap.protocol import rap_pb2  # noqa: E402
from rap.runtime import Runtime  # noqa: E402
from rap.server import start_server  # noqa: E402


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def verify_frozen() -> dict:
    manifest = json.loads(BUILD_SHA.read_text())
    for k, v in manifest.items():
        assert sha256_file(Path(k)) == v, f"Frozen mismatch: {k}"
    sigs = [sha256_bytes(x.DESCRIPTOR.serialized_pb) for x in (ipc, rap_pb2)]
    assert sigs == [
        "459b88260a0773f09fcd1b628616c93664d79f397fa97a2ae11739cf0d9aa434",
        "cc394844a090d06d172555e6ca2ea1aefd0426224435f1e9b2165e48b096603b",
    ], f"Unexpected upstream protobuf signatures: {sigs}"
    return dict(
        xr_commit="6865484ca739228f814a6a1485e0d66db23846c5",
        proto_signatures=sigs,
        modules={
            m: sha256_file(Path(sys.modules[m].__file__))
            for m in ("execution.gateway", "execution.ipc", "rap.runtime", "rap.adapters.mock")
        },
    )


def vdist(a, b) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b, strict=False)))


def compute_ref(ee, tgt, max_ref=0.15):
    ref = [(t - e) * g for t, e, g in zip(tgt, ee, GAIN_XYZ, strict=False)]
    n = math.sqrt(sum(v * v for v in ref))
    if n > max_ref:
        ref = [v * (max_ref / n) for v in ref]
        n = max_ref
    dur = max(0.45, min(1.50, n / 0.11))
    return ref, dur


class DispatchEntry:
    """Shared RUA Skill Entry converged on identically by Direct and XR-Hosted paths."""

    def __init__(self, token: int):
        self.token = token
        self.pending_pkt: tuple[float, ...] | None = None
        self.call_count = 0
        self.log: list[dict] = []

    def submit_skill(self, req_id: str, tool: str, args: dict) -> dict:
        self.call_count += 1
        cid = int(args["cid"])
        epoch = int(args["epoch"])
        tok = int(args.get("token", self.token))
        if tool == "move":
            ref = args["ref_xyz"]
            dur = float(args["dur_s"])
            self.pending_pkt = (
                1.0,
                float(cid),
                float(epoch),
                float(ref[0]),
                float(ref[1]),
                float(ref[2]),
                dur,
                0.0,
                float(tok),
                0.0,
                0.0,
            )
        elif tool == "cancel":
            self.pending_pkt = (
                2.0,
                float(cid),
                float(epoch),
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                float(tok),
                0.0,
                0.0,
            )
        elif tool == "release":
            self.pending_pkt = (
                4.0,
                float(cid),
                float(epoch),
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                float(tok),
                0.0,
                0.0,
            )
        else:
            raise ValueError(f"unknown tool: {tool}")
        rec = dict(req_id=req_id, tool=tool, cid=cid, epoch=epoch, call_idx=self.call_count)
        self.log.append(rec)
        return rec

    def pop_pkt(self) -> tuple[float, ...]:
        if self.pending_pkt is not None:
            p = self.pending_pkt
            self.pending_pkt = None
            return p
        return (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, float(self.token), 0.0, 0.0)


class XRHostBridge:
    """Real upstream XR-Harness stack: Worker -> gRPC IPC -> Gateway -> RAP -> Custom Go2X5Adapter."""

    def __init__(self, entry: DispatchEntry, *, release_on_completion: bool = False):
        self.entry = entry
        self.release_on_completion = release_on_completion
        self.stop_evt = threading.Event()
        self.ready_evt = threading.Event()
        self.err: BaseException | None = None
        self.stop_calls: list[str] = []
        self.rpc_latencies_ms: list[float] = []
        self.traces: list[dict] = []
        self.active_owner = ""
        self.active_token = ""
        self.active_meta = ()
        self._server = None
        self._gw = None
        self._addr = ""
        self._src = None
        self._model = None

        self.thread = threading.Thread(target=self._run_thread, daemon=True)
        self.thread.start()
        assert self.ready_evt.wait(15.0), "XR host failed to start"
        if self.err:
            raise self.err

    def _run_thread(self):
        tmp = tempfile.TemporaryDirectory()
        os.environ["CEREBELLUM_DATA_ROOT"] = os.environ["XRH_RAP_CREDENTIAL_DIR"] = tmp.name
        try:
            asyncio.run(self._serve())
        except BaseException as exc:
            self.err = exc
            self.ready_evt.set()
        finally:
            tmp.cleanup()

    async def _serve(self):
        bridge = self
        entry = self.entry

        class Go2X5Endpoint(MockAdapter):
            def __init__(self):
                super().__init__()
                self.capabilities = [x for x in self.capabilities if x.access == "read"]
                fields = {k: dict(type="string") for k in ["scope", "payload", "sha", "session"]}
                self._add(
                    "robot",
                    "submit_skill",
                    "action",
                    object_schema(fields, fields),
                    object_schema(
                        dict(
                            completion=dict(const="commands_sent"), evidence_id=dict(type="string")
                        ),
                        ["completion", "evidence_id"],
                    ),
                    supported_completions=["commands_sent"],
                    release_on_completion=bridge.release_on_completion,
                )
                self.retired = False

            def validate(self, targets):
                assert len(targets) == 1 and targets[0]["capability"] == "submit_skill"

            def execute(self, targets, context):
                context.checkpoint()
                a = targets[0]["action"]
                if self.retired:
                    raise RuntimeError("adapter_retired_by_stop")
                assert a["scope"] == "r32_go2x5"
                assert sha256_bytes(a["payload"].encode()) == a["sha"], "payload sha256 mismatch"
                assert a["session"] == bridge.active_owner, "session owner mismatch"
                req = json.loads(a["payload"])
                assert context.request_id == req["id"]
                context.checkpoint()
                entry.submit_skill(req["id"], req["tool"], req["args"])
                return dict(completion="commands_sent", evidence_id="r32-" + context.request_id)

            def stop(self, reason):
                bridge.stop_calls.append(str(reason))
                self.retired = True
                super().stop(reason)

        model = Go2X5Endpoint()
        self._model = model
        runtime = Runtime(
            model.capabilities, model, model, devices=model.devices, runtime_id="r32-go2x5"
        )
        service, port = await start_server(runtime, bind="127.0.0.1:0")
        address = f"127.0.0.1:{port}"
        self._addr = address
        try:
            async with Client(address) as client:
                desc = await client.describe()
                src = dict(
                    pin=dict(rap_addr=address, runtime_id=desc.runtime_id),
                    bindings=declaration_bindings(dictionary(desc), {("robot", "submit_skill")}),
                )
                self._src = src
                gw = Gateway(lambda: [address])
                self._gw = gw
                server = Server(gw).start()
                self._server = server
                try:
                    self._mint_worker_sync("r32-w1")
                    self._channel = grpc.insecure_channel(server.endpoints[0])
                    self._stub = rpc.MotionStub(self._channel)
                    self.ready_evt.set()
                    await asyncio.to_thread(self.stop_evt.wait)
                    self._channel.close()
                finally:
                    server.close()
        finally:
            await service.stop(0)
            await runtime.close()

    def _mint_worker_sync(self, task_id: str) -> tuple[str, str, tuple]:
        worker = self._server.worker_environment(
            [self._addr], task_id=task_id, expected_sources={self._addr: self._src}
        )
        owner = worker["CEREBELLUM_COMMAND_OWNER"]
        tok = self._server.reserve_worker(owner, with_tokens=True)
        meta = (
            ("x-platform-device", self._addr),
            ("x-platform-owner", owner),
            ("x-platform-token", worker["CEREBELLUM_COMMAND_TOKEN"]),
        )
        self.active_owner = owner
        self.active_token = tok
        self.active_meta = meta
        return owner, tok, meta

    def revoke_active_worker(self) -> dict:
        owner = self.active_owner
        tok = self.active_token
        failures = self._server.revoke_worker(owner, reservation_token=tok)
        snap = self._gw.snapshot(self._addr)
        return dict(
            revoked_owner=owner, failures=list(failures), reservation_after=snap.get("reservation")
        )

    def reauthorize_new_worker(self, task_id: str = "r32-w2") -> dict:
        self._model.retired = False
        owner, tok, meta = self._mint_worker_sync(task_id)
        return dict(
            new_owner=owner,
            has_reservation=self._gw.snapshot(self._addr).get("reservation") is not None,
        )

    def send_rpc(
        self, req_id: str, tool: str, args: dict, *, meta_override=None, owner_override=None
    ) -> dict:
        owner = owner_override or self.active_owner
        meta = meta_override or self.active_meta
        raw = json.dumps(dict(id=req_id, tool=tool, args=args), allow_nan=False, sort_keys=True)
        fields = dict(scope="r32_go2x5", session=owner, payload=raw, sha=sha256_bytes(raw.encode()))
        cmd = ipc.ActionInput(
            request_id=req_id,
            sequence=1,
            targets=[
                ipc.ActionTarget(instance_id="robot", capability="submit_skill", action=fields)
            ],
        )
        states = []
        err_code = ""
        err_detail = ""
        ev_id = ""
        t0 = time.perf_counter_ns()
        try:
            for pkt in self._stub.ExecuteAction(iter([cmd]), metadata=meta, timeout=6.0):
                states.append(pkt.action.status)
                if pkt.action.error:
                    err_detail = pkt.action.error
                if "evidence_id" in pkt.action.result:
                    ev_id = pkt.action.result["evidence_id"]
        except grpc.RpcError as exc:
            err_code = str(exc.code().name)
            err_detail = str(exc.details())
        dt_ms = (time.perf_counter_ns() - t0) / 1e6
        self.rpc_latencies_ms.append(dt_ms)
        rec = dict(
            req_id=req_id,
            tool=tool,
            states=states,
            evidence_id=ev_id,
            err_code=err_code,
            err_detail=err_detail,
            latency_ms=round(dt_ms, 3),
        )
        self.traces.append(rec)
        return rec

    def close(self):
        self.stop_evt.set()
        self.thread.join(10.0)
        if self.err:
            raise self.err


def launch_testbed(run_dir: Path, token: int, phase: int, shift: int, dur_ticks: int):
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    cache_dir = run_dir / "cache"
    shutil.copytree(PRECOMP_CACHE, cache_dir)
    dist_file = run_dir / "disturbances.txt"
    dist_file.write_text("")
    sock_py, sock_cpp = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    env = dict(
        os.environ,
        R32_ISLAND="1",
        CHANNEL=str(sock_cpp.fileno()),
        TOKEN=str(token),
        OCS2_CODEGEN_DIR=str(cache_dir),
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
    cmd = [
        str(EXE),
        str(SCENE_EMPTY),
        str(TASK),
        str(cache_dir),
        str(URDF),
        str(phase),
        str(shift),
        str(dur_ticks),
        str(dist_file),
        "0.0",
    ]
    logf = (run_dir / "plant.log").open("wb")
    proc = subprocess.Popen(
        cmd, cwd=run_dir, env=env, pass_fds=[sock_cpp.fileno()], stdout=logf, stderr=logf
    )
    sock_cpp.close()
    sock_py.settimeout(30.0)
    return proc, sock_py, logf, cache_dir


def read_states_xyz(run_dir: Path) -> list[tuple[int, int, float, float, float]]:
    raw = (run_dir / "states.bin").read_bytes()
    n = len(raw) // (64 * 8)
    out = []
    for i in range(n):
        off = i * 64 * 8
        step, _, mode = struct.unpack_from("<3d", raw, off)
        x, y, z = struct.unpack_from("<3d", raw, off + 15 * 8)
        out.append((int(step), int(mode), x, y, z))
    return out


def read_csv_rows(p: Path) -> list[dict]:
    if not p.exists():
        return []
    with p.open() as f:
        return list(csv.DictReader(f))


def run_paired_handoff(name: str, use_xr: bool, silent: bool = False) -> dict:
    run_dir = OUT_DIR / name
    token = 7771234
    entry = DispatchEntry(token)
    xr = XRHostBridge(entry, release_on_completion=False) if use_xr else None
    proc, sock, logf, cache_dir = launch_testbed(
        run_dir, token, phase=1, shift=-10, dur_ticks=1450 if not silent else 950
    )
    d1 = (0.045, 0.030, -0.032)
    d2 = (0.040, -0.032, 0.022)
    d3 = (0.000, 0.000, 0.012)
    origin = None
    cid = 0
    stage = "s1"
    sub = 0
    t_handoff = 550
    t_s2_end = 1050
    t_end = 1400 if not silent else 900
    released = False
    t_wall0 = time.monotonic()

    def send(tool, args):
        nonlocal cid
        cid += 1
        args = dict(args, cid=cid)
        req_id = f"{name}-{cid}"
        if xr is not None:
            r = xr.send_rpc(req_id, tool, args)
            assert r["states"][-1] == "succeeded", f"XR RPC failed: {r}"
        else:
            entry.submit_skill(req_id, tool, args)

    try:
        while True:
            raw = sock.recv(FEED_STRUCT.size)
            if not raw:
                break
            row = FEED_STRUCT.unpack(raw)
            if row[29] > 0.5:
                break
            tick = int(row[0])
            epoch = int(row[5])
            active = row[7] > 0.5
            ee = row[8:11]
            if tick == 0:
                origin = ee
                w1 = tuple(o + d for o, d in zip(origin, d1, strict=False))
                w2 = tuple(o + d for o, d in zip(origin, d2, strict=False))
                w3 = tuple(o + d for o, d in zip(origin, d3, strict=False))
            if not released:
                if tick >= t_end:
                    send("release", dict(epoch=epoch))
                    released = True
                elif not active:
                    if stage == "s1":
                        if vdist(ee, w1) * 1000.0 <= 2.0 or sub >= 4 or tick >= t_handoff - 100:
                            stage = "s1_hold"
                        else:
                            sub += 1
                            ref, dur = compute_ref(ee, w1)
                            send("move", dict(epoch=epoch, ref_xyz=ref, dur_s=dur))
                    elif stage == "s1_hold" and (not silent) and tick >= t_handoff:
                        stage = "s2"
                        sub = 0
                    elif stage == "s2":
                        if vdist(ee, w2) * 1000.0 <= 2.0 or sub >= 4 or tick >= t_s2_end - 100:
                            stage = "s2_hold"
                        else:
                            sub += 1
                            ref, dur = compute_ref(ee, w2)
                            send("move", dict(epoch=epoch, ref_xyz=ref, dur_s=dur))
                    elif stage == "s2_hold" and tick >= t_s2_end:
                        stage = "s3"
                        sub = 0
                    elif stage == "s3":
                        if vdist(ee, w3) * 1000.0 <= 2.0 or sub >= 4 or tick >= t_end - 80:
                            stage = "s3_hold"
                        else:
                            sub += 1
                            ref, dur = compute_ref(ee, w3)
                            send("move", dict(epoch=epoch, ref_xyz=ref, dur_s=dur))
            sock.sendall(CMD_STRUCT.pack(*entry.pop_pkt()))
    finally:
        sock.close()
        proc.wait()
        logf.close()
        shutil.rmtree(cache_dir, ignore_errors=True)
        if xr is not None:
            rev = xr.revoke_active_worker()
            xr.close()
        else:
            rev = None

    st = read_states_xyz(run_dir)
    mk = read_csv_rows(run_dir / "markers.csv")
    k0 = int([m["step"] for m in mk if m["event"] == "origin"][0])
    p0 = st[k0][2:5]
    w1 = tuple(o + d for o, d in zip(p0, d1, strict=False))
    w2 = tuple(o + d for o, d in zip(p0, d2, strict=False))
    w3 = tuple(o + d for o, d in zip(p0, d3, strict=False))

    def peak_mm(tick_end, goal):
        idx = k0 + tick_end * 5
        return max(vdist(st[j][2:5], goal) * 1000.0 for j in range(idx - 250, idx))

    lats = sorted(xr.rpc_latencies_ms) if xr else []
    return dict(
        case=name,
        mode=("xr" if use_xr else "direct"),
        silent=silent,
        wall_s=round(time.monotonic() - t_wall0, 3),
        backend_calls=entry.call_count,
        s1_peak_mm=round(peak_mm(t_handoff, w1), 4),
        s2_peak_mm=round(peak_mm(t_s2_end, w2), 4) if not silent else -1.0,
        s3_peak_mm=round(peak_mm(t_end, w3), 4) if not silent else round(peak_mm(t_end, w1), 4),
        stop_calls=xr.stop_calls if xr else [],
        revocation=rev,
        rpc_count=len(lats),
        rpc_p50_ms=round(lats[len(lats) // 2], 3) if lats else 0.0,
        rpc_p95_ms=round(lats[int(len(lats) * 0.95)], 3) if lats else 0.0,
        rpc_max_ms=round(max(lats), 3) if lats else 0.0,
        rpc_all_ms=[round(x, 3) for x in lats],
        hold_ok=any(m["event"] == "HOLD" for m in mk),
        safety_stops=[m["event"] for m in mk if m["event"].startswith("SAFETY_STOP")],
        states_len=len(st),
        _run_dir=str(run_dir),
    )


def run_x3_release_on_completion() -> dict:
    entry = DispatchEntry(777333)
    xr = XRHostBridge(entry, release_on_completion=True)
    try:
        r1 = xr.send_rpc("x3-1", "move", dict(cid=1, epoch=1, ref_xyz=[0.01, 0.0, 0.0], dur_s=0.5))
        stops_after_1 = list(xr.stop_calls)
        r2 = xr.send_rpc("x3-2", "move", dict(cid=2, epoch=1, ref_xyz=[0.01, 0.0, 0.0], dur_s=0.5))
        return dict(
            case="X3_release_on_completion_true",
            first_rpc=r1,
            stop_calls_after_first=stops_after_1,
            second_rpc=r2,
            backend_calls=entry.call_count,
            conflict_confirmed=(
                len(stops_after_1) >= 1 and (not r2["states"] or r2["states"][-1] != "succeeded")
            ),
        )
    finally:
        xr.close()


def run_x4_idempotent_and_conflict() -> dict:
    run_dir = OUT_DIR / "X4_idempotent_conflict"
    token = 777444
    entry = DispatchEntry(token)
    xr = XRHostBridge(entry, release_on_completion=False)
    proc, sock, logf, cache_dir = launch_testbed(run_dir, token, phase=0, shift=0, dur_ticks=450)
    r_first = r_retry = r_conflict = None
    calls_after_first = calls_after_retry = calls_after_conflict = -1
    released = False
    try:
        while True:
            raw = sock.recv(FEED_STRUCT.size)
            if not raw:
                break
            row = FEED_STRUCT.unpack(raw)
            if row[29] > 0.5:
                break
            tick = int(row[0])
            epoch = int(row[5])
            if tick == 10:
                args1 = dict(cid=1, epoch=epoch, ref_xyz=[0.04, 0.02, -0.02], dur_s=0.8)
                r_first = xr.send_rpc("x4-same-id", "move", args1)
                calls_after_first = entry.call_count
                r_retry = xr.send_rpc("x4-same-id", "move", args1)
                calls_after_retry = entry.call_count
                args_mut = dict(cid=1, epoch=epoch, ref_xyz=[0.04, -0.05, 0.03], dur_s=0.8)
                r_conflict = xr.send_rpc("x4-same-id", "move", args_mut)
                calls_after_conflict = entry.call_count
            elif tick >= 400 and not released:
                xr.send_rpc("x4-rel", "release", dict(cid=2, epoch=epoch))
                released = True
            sock.sendall(CMD_STRUCT.pack(*entry.pop_pkt()))
    finally:
        sock.close()
        proc.wait()
        logf.close()
        shutil.rmtree(cache_dir, ignore_errors=True)
        xr.revoke_active_worker()
        xr.close()

    ev = read_csv_rows(run_dir / "events.csv")
    submits = [e for e in ev if e["event"] == "submit"]
    return dict(
        case="X4_idempotent_and_conflict",
        first=r_first,
        retry=r_retry,
        conflict=r_conflict,
        calls_after_first=calls_after_first,
        calls_after_retry=calls_after_retry,
        calls_after_conflict=calls_after_conflict,
        plant_submits=len(submits),
        passed=(
            r_first["states"][-1] == "succeeded"
            and r_retry["states"][-1] == "succeeded"
            and calls_after_first == 1
            and calls_after_retry == 1
            and calls_after_conflict == 1
            and r_conflict["err_code"] == "ALREADY_EXISTS"
            and len(submits) == 1
        ),
    )


def run_x5_cancel_and_stale_epoch() -> dict:
    run_dir = OUT_DIR / "X5_cancel_stale_epoch"
    token = 777555
    entry = DispatchEntry(token)
    xr = XRHostBridge(entry, release_on_completion=False)
    proc, sock, logf, cache_dir = launch_testbed(run_dir, token, phase=2, shift=8, dur_ticks=850)
    origin = None
    w_old = w_new = None
    cid = 0
    cancelled = False
    stale_sent = False
    cancel_ep = None
    sub_new = 0
    released = False

    def send(tool, args):
        nonlocal cid
        cid += 1
        args = dict(args, cid=cid)
        r = xr.send_rpc(f"x5-{cid}", tool, args)
        assert r["states"][-1] == "succeeded", f"X5 RPC failed: {r}"
        return r

    try:
        while True:
            raw = sock.recv(FEED_STRUCT.size)
            if not raw:
                break
            row = FEED_STRUCT.unpack(raw)
            if row[29] > 0.5:
                break
            tick = int(row[0])
            epoch = int(row[5])
            active = row[7] > 0.5
            ee = row[8:11]
            if tick == 0:
                origin = ee
                w_old = (origin[0] + 0.045, origin[1] + 0.050, origin[2] - 0.030)
                w_new = (origin[0] + 0.040, origin[1] - 0.045, origin[2] + 0.025)
            if tick == 10:
                ref, dur = compute_ref(ee, w_old)
                send("move", dict(epoch=epoch, ref_xyz=ref, dur_s=dur))
            elif tick == 55 and active and not cancelled:
                cancelled = True
                cancel_ep = epoch
                send("cancel", dict(epoch=epoch))
            elif cancelled and (not stale_sent) and epoch > cancel_ep:
                stale_sent = True
                send("move", dict(epoch=cancel_ep, ref_xyz=[0.0, 0.05, 0.0], dur_s=0.6))
            elif stale_sent and (not active) and (not released) and tick < 750:
                if vdist(ee, w_new) * 1000.0 > 2.2 and sub_new < 4:
                    sub_new += 1
                    ref, dur = compute_ref(ee, w_new)
                    send("move", dict(epoch=epoch, ref_xyz=ref, dur_s=dur))
            elif tick >= 800 and not released:
                released = True
                send("release", dict(epoch=epoch))
            sock.sendall(CMD_STRUCT.pack(*entry.pop_pkt()))
    finally:
        sock.close()
        proc.wait()
        logf.close()
        shutil.rmtree(cache_dir, ignore_errors=True)
        xr.revoke_active_worker()
        xr.close()

    st = read_states_xyz(run_dir)
    mk = read_csv_rows(run_dir / "markers.csv")
    ev = read_csv_rows(run_dir / "events.csv")
    k0 = int([m["step"] for m in mk if m["event"] == "origin"][0])
    p0 = st[k0][2:5]
    w_new_true = (p0[0] + 0.040, p0[1] - 0.045, p0[2] + 0.025)
    idx_end = k0 + 800 * 5
    final_peak_mm = max(
        vdist(st[j][2:5], w_new_true) * 1000.0 for j in range(idx_end - 250, idx_end)
    )
    cancels = [e for e in ev if e["event"] == "cancel"]
    wrong_gen = [e for e in ev if e["event"] == "wrong_generation"]
    return dict(
        case="X5_cancel_and_stale_epoch",
        cancels=len(cancels),
        wrong_gen_rejected=len(wrong_gen),
        final_w_new_peak_mm=round(final_peak_mm, 3),
        rpc_latencies_ms=[round(x, 3) for x in xr.rpc_latencies_ms],
        passed=(len(cancels) == 1 and len(wrong_gen) == 1 and final_peak_mm <= 4.0),
    )


def run_x6_revoke_reauth_posthold() -> dict:
    run_dir = OUT_DIR / "X6_revoke_reauth_posthold"
    token = 777666
    entry = DispatchEntry(token)
    xr = XRHostBridge(entry, release_on_completion=False)
    proc, sock, logf, cache_dir = launch_testbed(run_dir, token, phase=3, shift=-14, dur_ticks=1250)
    origin = None
    w1 = w2 = None
    cid = 0
    phase = "w1_reach"
    sub = 0
    rev_res = None
    stale_rpc = None
    reauth_res = None
    calls_before_stale = calls_after_stale = -1
    old_meta = None
    old_owner = ""
    released = False

    def send(tool, args, tag):
        nonlocal cid
        cid += 1
        args = dict(args, cid=cid)
        return xr.send_rpc(f"x6-{tag}-{cid}", tool, args)

    try:
        while True:
            raw = sock.recv(FEED_STRUCT.size)
            if not raw:
                break
            row = FEED_STRUCT.unpack(raw)
            if row[29] > 0.5:
                break
            tick = int(row[0])
            epoch = int(row[5])
            active = row[7] > 0.5
            ee = row[8:11]
            if tick == 0:
                origin = ee
                w1 = (origin[0] + 0.040, origin[1] + 0.025, origin[2] - 0.025)
                w2 = (origin[0] + 0.035, origin[1] - 0.030, origin[2] + 0.020)
            if phase == "w1_reach" and not active:
                if vdist(ee, w1) * 1000.0 <= 2.5 or sub >= 3 or tick >= 420:
                    phase = "revoke_now"
                else:
                    sub += 1
                    ref, dur = compute_ref(ee, w1)
                    r = send("move", dict(epoch=epoch, ref_xyz=ref, dur_s=dur), "w1")
                    assert r["states"][-1] == "succeeded"
            elif phase == "revoke_now" and tick >= 450:
                old_meta = xr.active_meta
                old_owner = xr.active_owner
                rev_res = xr.revoke_active_worker()
                calls_before_stale = entry.call_count
                stale_rpc = xr.send_rpc(
                    "x6-stale-after-revoke",
                    "move",
                    dict(cid=999, epoch=epoch, ref_xyz=[0.0, 0.04, 0.0], dur_s=0.6),
                    meta_override=old_meta,
                    owner_override=old_owner,
                )
                calls_after_stale = entry.call_count
                reauth_res = xr.reauthorize_new_worker("r32-w2-reauth")
                phase = "w2_reach"
                sub = 0
            elif phase == "w2_reach" and not active:
                if vdist(ee, w2) * 1000.0 <= 2.5 or sub >= 4 or tick >= 950:
                    phase = "w2_hold"
                else:
                    sub += 1
                    ref, dur = compute_ref(ee, w2)
                    r = send("move", dict(epoch=epoch, ref_xyz=ref, dur_s=dur), "w2")
                    assert r["states"][-1] == "succeeded"
            elif phase == "w2_hold" and tick >= 1000 and not released:
                released = True
                r = send("release", dict(epoch=epoch), "rel")
                assert r["states"][-1] == "succeeded"
                phase = "post_hold_obs"
            elif phase == "post_hold_obs" and tick == 1100:
                send("move", dict(epoch=epoch, ref_xyz=[0.05, 0.0, 0.0], dur_s=0.5), "posthold")
                phase = "done"
            sock.sendall(CMD_STRUCT.pack(*entry.pop_pkt()))
    finally:
        sock.close()
        proc.wait()
        logf.close()
        shutil.rmtree(cache_dir, ignore_errors=True)
        xr.revoke_active_worker()
        xr.close()

    st = read_states_xyz(run_dir)
    mk = read_csv_rows(run_dir / "markers.csv")
    ev = read_csv_rows(run_dir / "events.csv")
    k0 = int([m["step"] for m in mk if m["event"] == "origin"][0])
    kh = int([m["step"] for m in mk if m["event"] == "HOLD"][0])
    p0 = st[k0][2:5]
    w1_t = (p0[0] + 0.040, p0[1] + 0.025, p0[2] - 0.025)
    w2_t = (p0[0] + 0.035, p0[1] - 0.030, p0[2] + 0.020)
    w1_pk = max(vdist(st[j][2:5], w1_t) * 1000.0 for j in range(k0 + 450 * 5 - 200, k0 + 450 * 5))
    w2_pk = max(vdist(st[j][2:5], w2_t) * 1000.0 for j in range(k0 + 1000 * 5 - 200, k0 + 1000 * 5))
    post_hold_drift_mm = max(vdist(st[j][2:5], st[kh][2:5]) * 1000.0 for j in range(kh, len(st)))
    post_hold_modes_ok = all(st[j][1] == 3 for j in range(kh, len(st)))
    post_hold_submits = [e for e in ev if e["event"] == "submit" and int(e["step"]) > kh]
    return dict(
        case="X6_revoke_reauth_posthold",
        w1_peak_mm=round(w1_pk, 3),
        w2_peak_mm=round(w2_pk, 3),
        revocation=rev_res,
        stale_rpc=stale_rpc,
        stale_zero_backend_dispatch=(calls_before_stale == calls_after_stale),
        reauth=reauth_res,
        post_hold_modes_ok=post_hold_modes_ok,
        post_hold_drift_mm=round(post_hold_drift_mm, 3),
        post_hold_plant_submits=len(post_hold_submits),
        passed=(
            w1_pk <= 4.0
            and w2_pk <= 4.0
            and rev_res["reservation_after"] is None
            and stale_rpc["err_code"] != ""
            and calls_before_stale == calls_after_stale
            and reauth_res["has_reservation"]
            and post_hold_modes_ok
            and post_hold_drift_mm <= 1.0
            and len(post_hold_submits) == 0
        ),
    )


def compare_trajectories(dir_a: Path, dir_b: Path) -> dict:
    a = read_states_xyz(dir_a)
    b = read_states_xyz(dir_b)
    assert len(a) == len(b), f"length mismatch {len(a)} vs {len(b)}"
    max_diff_mm = max(vdist(x[2:5], y[2:5]) * 1000.0 for x, y in zip(a, b, strict=False))
    raw_eq = (dir_a / "states.bin").read_bytes() == (dir_b / "states.bin").read_bytes()
    return dict(steps=len(a), max_tcp_diff_mm=round(max_diff_mm, 6), states_bin_bit_exact=raw_eq)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    meta = verify_frozen()
    print("Frozen + Upstream XR Verified:", json.dumps(meta), flush=True)

    x1_d = run_paired_handoff("X1_handoff_direct", use_xr=False, silent=False)
    x1_x = run_paired_handoff("X1_handoff_xr", use_xr=True, silent=False)
    x1_eq = compare_trajectories(Path(x1_d["_run_dir"]), Path(x1_x["_run_dir"]))
    print(
        "X1 Handoff:",
        x1_eq,
        "Direct:",
        x1_d["s1_peak_mm"],
        x1_d["s2_peak_mm"],
        x1_d["s3_peak_mm"],
        "XR RPC p50/p95/max ms:",
        x1_x["rpc_p50_ms"],
        x1_x["rpc_p95_ms"],
        x1_x["rpc_max_ms"],
        flush=True,
    )

    x2_d = run_paired_handoff("X2_silent_direct", use_xr=False, silent=True)
    x2_x = run_paired_handoff("X2_silent_xr", use_xr=True, silent=True)
    x2_eq = compare_trajectories(Path(x2_d["_run_dir"]), Path(x2_x["_run_dir"]))
    print(
        "X2 Silent:",
        x2_eq,
        "XR RPC p50/max ms:",
        x2_x["rpc_p50_ms"],
        x2_x["rpc_max_ms"],
        flush=True,
    )

    x3 = run_x3_release_on_completion()
    print(
        "X3 release_on_completion=True conflict_confirmed:",
        x3["conflict_confirmed"],
        x3["stop_calls_after_first"],
        flush=True,
    )

    x4 = run_x4_idempotent_and_conflict()
    print(
        "X4 Idempotent & Conflict passed:",
        x4["passed"],
        "conflict_code:",
        x4["conflict"]["err_code"],
        flush=True,
    )

    x5 = run_x5_cancel_and_stale_epoch()
    print(
        "X5 Cancel & Stale Epoch passed:",
        x5["passed"],
        "w_new_peak_mm:",
        x5["final_w_new_peak_mm"],
        flush=True,
    )

    x6 = run_x6_revoke_reauth_posthold()
    print(
        "X6 Revoke + Reauth + Post-HOLD passed:",
        x6["passed"],
        "stale_code:",
        x6["stale_rpc"]["err_code"],
        "w2_peak_mm:",
        x6["w2_peak_mm"],
        "post_hold_drift_mm:",
        x6["post_hold_drift_mm"],
        flush=True,
    )

    all_lats = sorted(x1_x["rpc_all_ms"] + x2_x["rpc_all_ms"] + x5["rpc_latencies_ms"])
    summary = dict(
        meta=meta,
        X1=dict(direct=x1_d, xr=x1_x, equivalence=x1_eq),
        X2=dict(direct=x2_d, xr=x2_x, equivalence=x2_eq),
        X3=x3,
        X4=x4,
        X5=x5,
        X6=x6,
        pooled_rpc_latency_ms=dict(
            n=len(all_lats),
            p50=round(all_lats[len(all_lats) // 2], 3) if all_lats else 0.0,
            p95=round(all_lats[int(len(all_lats) * 0.95)], 3) if all_lats else 0.0,
            max=round(max(all_lats), 3) if all_lats else 0.0,
            all=all_lats,
        ),
        all_passed=bool(
            x1_eq["max_tcp_diff_mm"] <= 0.05
            and x1_x["s1_peak_mm"] <= 4.0
            and x1_x["s2_peak_mm"] <= 4.0
            and x1_x["s3_peak_mm"] <= 4.0
            and x2_eq["max_tcp_diff_mm"] <= 0.05
            and x2_x["s1_peak_mm"] <= 4.0
            and x3["conflict_confirmed"]
            and x4["passed"]
            and x5["passed"]
            and x6["passed"]
        ),
    )
    (OUT_DIR / "xr_results.json").write_text(json.dumps(summary, indent=2))
    print("\n=== STUDY II (X) ALL PASSED:", summary["all_passed"], "===", flush=True)


if __name__ == "__main__":
    main()
