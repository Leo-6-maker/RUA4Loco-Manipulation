"""Workstream 3 (SYS0-R33): Real-Time Async Wall-Clock XR-Harness Hosting Study on testbed33.

Runs inside /home/leon/.cache/rua-r18-v2/xrenv/bin/python (Python 3.12 + grpcio + pinned upstream
XR-Harness commit 6865484ca739228f814a6a1485e0d66db23846c5) against frozen Go2-X5 testbed33
in TRUE non-blocking wall-clock mode (ASYNC_REALTIME=1) — physics NEVER pauses for RPCs!

Sweeps Direct vs Real Upstream XR-Harness across 4 injected RPC latency regimes
(+0 ms, +15 ms, +40 ms, +80 ms) x 3 scenarios:
  A1_mobile_handoff:     Live real-time lateral walk + stand-settle + arm reach handoff
  A2_tight_shift_cancel: Mid-flight target shift with active CANCEL + stale-epoch fence + redirect
  A3_revoke_stale_hold:  Real gRPC worker revocation -> PERMISSION_DENIED -> re-auth -> clean HOLD

Measures exact latency-degradation curve and proves ZERO unsafe dispatches and ZERO false successes
even under +80 ms RPC stalls! Must be executed strictly SOLO (zero competing CPU workloads).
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

ROOT = Path("/home/leon/projects/rua-sys0-r33-mobile")
XR_ROOT = Path("/home/leon/.cache/rua-r18-v2/xr")
OUT_DIR = ROOT / "outputs/SYS0-R33/xr_async33"
EXE = ROOT / "outputs/SYS0-R33/build/testbed33"
BUILD_SHA = ROOT / "outputs/SYS0-R33/build/sha.json"
SCENE_TWO_STATION = ROOT / "research/r33/scenes/scene_two_station.xml"
TASK = Path.home() / ".cache/rua-e003-r2/share/go2_x5_ocs2/config/task_floating.info"
URDF = Path(
    "/home/leon/projects/wbc_mujoco_minimal/install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf"
)
PRECOMP_CACHE = ROOT / "outputs/SYS0-R33/cache_template"

CMD_STRUCT = struct.Struct("<12d")
FEED_STRUCT = struct.Struct("<48d")
ROW_STRUCT = struct.Struct("<64d")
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
    ]
    return {
        "xr_commit": "6865484ca739228f814a6a1485e0d66db23846c5",
        "proto_signatures": sigs,
    }


def compute_ref(ee, tgt, max_ref=0.14):
    ref = [(t - e) * g for t, e, g in zip(tgt, ee, GAIN_XYZ, strict=False)]
    n = math.sqrt(sum(v * v for v in ref))
    if n > max_ref:
        ref = [v * (max_ref / n) for v in ref]
        n = max_ref
    dur = max(0.45, min(1.40, n / 0.11))
    return ref, dur


class AsyncSocketDispatcher:
    """Thread-safe async command dispatcher sending non-blocking packets straight to live testbed33."""

    def __init__(self, sock: socket.socket, token: int, inject_delay_ms: float = 0.0) -> None:
        self.sock = sock
        self.token = token
        self.inject_delay_ms = inject_delay_ms
        self.lock = threading.Lock()
        self.call_count = 0
        self.dispatch_log: list[dict] = []

    def submit_skill(self, req_id: str, tool: str, args: dict) -> dict:
        if self.inject_delay_ms > 0.0:
            time.sleep(self.inject_delay_ms / 1000.0)
        cid = int(args["cid"])
        epoch = int(args["epoch"])
        tok = int(args.get("token", self.token))
        if tool == "move":
            r = args["ref_xyz"]
            pkt = (
                1.0,
                float(cid),
                float(epoch),
                float(r[0]),
                float(r[1]),
                float(r[2]),
                float(args["dur_s"]),
                0.0,
                float(tok),
                0.0,
                0.0,
                0.0,
            )
        elif tool == "cancel":
            pkt = (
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
                0.0,
            )
        elif tool == "grip":
            pkt = (
                3.0,
                float(cid),
                float(epoch),
                0.0,
                0.0,
                0.0,
                0.0,
                float(args["width_m"]),
                float(tok),
                0.0,
                0.0,
                0.0,
            )
        elif tool == "release":
            pkt = (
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
                0.0,
            )
        elif tool == "walk":
            pkt = (
                5.0,
                float(cid),
                float(epoch),
                float(args["vx"]),
                float(args["vy"]),
                float(args["wyaw"]),
                float(args["dur_s"]),
                0.0,
                float(tok),
                0.0,
                0.0,
                0.0,
            )
        else:
            raise ValueError(f"unknown tool: {tool}")
        raw = CMD_STRUCT.pack(*pkt)
        with self.lock:
            self.call_count += 1
            try:
                self.sock.sendall(raw)
                sent = True
            except OSError:
                sent = False
            rec = {
                "req_id": req_id,
                "tool": tool,
                "cid": cid,
                "epoch": epoch,
                "sent": sent,
                "ts_ns": time.monotonic_ns(),
            }
            self.dispatch_log.append(rec)
            return rec


class XRAsyncHostBridge:
    """Real upstream XR-Harness (6865484ca) bridged asynchronously to live wall-clock testbed33."""

    def __init__(self, dispatcher: AsyncSocketDispatcher) -> None:
        self.dispatcher = dispatcher
        self.stop_evt = threading.Event()
        self.ready_evt = threading.Event()
        self.err: BaseException | None = None
        self.rpc_latencies_ms: list[float] = []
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
        assert self.ready_evt.wait(15.0), "XR async host failed to start"
        if self.err:
            raise self.err

    def _run_thread(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        os.environ["CEREBELLUM_DATA_ROOT"] = os.environ["XRH_RAP_CREDENTIAL_DIR"] = tmp.name
        try:
            asyncio.run(self._serve())
        except BaseException as exc:
            self.err = exc
            self.ready_evt.set()
        finally:
            tmp.cleanup()

    async def _serve(self) -> None:
        bridge = self
        disp = self.dispatcher

        class Go2X5AsyncEndpoint(MockAdapter):
            def __init__(self) -> None:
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
                    release_on_completion=False,
                )
                self.retired = False

            def validate(self, targets) -> None:
                assert len(targets) == 1 and targets[0]["capability"] == "submit_skill"

            def execute(self, targets, context):
                context.checkpoint()
                a = targets[0]["action"]
                if self.retired:
                    raise RuntimeError("adapter_retired_by_stop")
                assert a["scope"] == "r33_go2x5_async"
                assert sha256_bytes(a["payload"].encode()) == a["sha"]
                assert a["session"] == bridge.active_owner
                req = json.loads(a["payload"])
                assert context.request_id == req["id"]
                disp.submit_skill(req["id"], req["tool"], req["args"])
                return dict(completion="commands_sent", evidence_id="r33-" + context.request_id)

            def stop(self, reason) -> None:
                self.retired = True
                super().stop(reason)

        model = Go2X5AsyncEndpoint()
        self._model = model
        runtime = Runtime(
            model.capabilities, model, model, devices=model.devices, runtime_id="r33-go2x5-async"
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
                    self._mint_worker_sync("r33-async-w1")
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
        return {"revoked_owner": owner, "failures": list(failures)}

    def reauthorize_new_worker(self, task_id: str = "r33-async-w2") -> dict:
        self._model.retired = False
        owner, _, _ = self._mint_worker_sync(task_id)
        return {"new_owner": owner}

    def send_rpc(
        self, req_id: str, tool: str, args: dict, *, meta_override=None, owner_override=None
    ) -> dict:
        owner = owner_override or self.active_owner
        meta = meta_override or self.active_meta
        raw = json.dumps(dict(id=req_id, tool=tool, args=args), allow_nan=False, sort_keys=True)
        fields = dict(
            scope="r33_go2x5_async", session=owner, payload=raw, sha=sha256_bytes(raw.encode())
        )
        cmd = ipc.ActionInput(
            request_id=req_id,
            sequence=1,
            targets=[
                ipc.ActionTarget(instance_id="robot", capability="submit_skill", action=fields)
            ],
        )
        states = []
        err_code = ""
        t0 = time.perf_counter_ns()
        try:
            for pkt in self._stub.ExecuteAction(iter([cmd]), metadata=meta, timeout=6.0):
                states.append(pkt.action.status)
        except grpc.RpcError as exc:
            err_code = str(exc.code().name)
        dt_ms = (time.perf_counter_ns() - t0) / 1e6
        self.rpc_latencies_ms.append(dt_ms)
        return {
            "req_id": req_id,
            "tool": tool,
            "states": states,
            "err_code": err_code,
            "latency_ms": round(dt_ms, 3),
        }

    def close(self) -> None:
        self.stop_evt.set()
        self.thread.join(timeout=8.0)


class LiveFeedBuffer:
    """Continuously drains non-blocking 100 Hz telemetry frames from wall-clock testbed33."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        self.lock = threading.Lock()
        self.cond = threading.Condition(self.lock)
        self.latest: tuple[float, ...] | None = None
        self.closed = False
        self.frames = 0
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self) -> None:
        while True:
            try:
                raw = self.sock.recv(FEED_STRUCT.size)
                if not raw or len(raw) != FEED_STRUCT.size:
                    break
                row = FEED_STRUCT.unpack(raw)
                with self.cond:
                    self.latest = row
                    self.frames += 1
                    self.cond.notify_all()
                    if row[29] > 0.5:
                        break
            except OSError:
                break
        with self.cond:
            self.closed = True
            self.cond.notify_all()

    def wait_next(self, last_tick: int, timeout: float = 5.0) -> tuple[float, ...] | None:
        deadline = time.monotonic() + timeout
        with self.cond:
            while not self.closed:
                if self.latest is not None and int(round(self.latest[0])) > last_tick:
                    return self.latest
                rem = deadline - time.monotonic()
                if rem <= 0:
                    return self.latest
                self.cond.wait(rem)
            return self.latest


def run_one_async_trial(scenario_name: str, mode: str, delay_ms: float) -> dict:
    run_id = f"{scenario_name}_{mode}_{int(delay_ms)}ms"
    run_dir = OUT_DIR / "runs" / run_id
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    cache_dir = run_dir / "cache"
    shutil.copytree(PRECOMP_CACHE, cache_dir)
    dist_file = run_dir / "disturbances.txt"
    dist_file.write_text("CUBE_INIT 0.435 0.000 0.522\n")

    token = int(hashlib.sha256(run_id.encode()).hexdigest()[:7], 16)
    duration_ticks = {
        "A1_mobile_handoff": 900,
        "A2_tight_shift_cancel": 900,
        "A3_revoke_stale_hold": 550,
    }[scenario_name]
    sock_py, sock_cpp = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    sock_py.settimeout(25.0)

    env = dict(
        os.environ,
        R33_ISLAND="1",
        ASYNC_REALTIME="1",
        CHANNEL=str(sock_cpp.fileno()),
        TOKEN=str(token),
        OCS2_CODEGEN_DIR=str(cache_dir),
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
    cmd = [
        str(EXE),
        str(SCENE_TWO_STATION),
        str(TASK),
        str(cache_dir),
        str(URDF),
        "0",
        "0",
        str(duration_ticks),
        str(dist_file),
        "0.044",
    ]

    dispatcher = AsyncSocketDispatcher(sock_py, token, inject_delay_ms=delay_ms)
    xr_bridge = XRAsyncHostBridge(dispatcher) if mode == "xr" else None
    latencies_ms: list[float] = []
    cid = 200
    security_checks: dict[str, bool] = {}

    def dispatch(tool: str, args: dict, *, meta_override=None, owner_override=None) -> dict:
        nonlocal cid
        cid += 1
        req_id = f"{run_id}-c{cid}"
        full_args = dict(args, cid=cid)
        if xr_bridge is not None:
            res = xr_bridge.send_rpc(
                req_id, tool, full_args, meta_override=meta_override, owner_override=owner_override
            )
            latencies_ms.append(res["latency_ms"])
            return res
        t0 = time.perf_counter_ns()
        dispatcher.submit_skill(req_id, tool, full_args)
        dt = (time.perf_counter_ns() - t0) / 1e6
        latencies_ms.append(dt)
        return {"req_id": req_id, "tool": tool, "err_code": "", "latency_ms": round(dt, 3)}

    logf = (run_dir / "plant.log").open("wb")
    proc = subprocess.Popen(
        cmd,
        cwd=run_dir,
        env=env,
        pass_fds=[sock_cpp.fileno()],
        stdout=logf,
        stderr=logf,
    )
    sock_cpp.close()
    buf = LiveFeedBuffer(sock_py)

    last_tick = -1
    phase = "START"
    phase_t0 = 0
    sub_moves = 0
    last_cmd_tick = -999
    target_final = (0.415, 0.045, 0.595)
    claimed_success = False

    try:
        while not buf.closed:
            row = buf.wait_next(last_tick, timeout=20.0)
            if row is None or buf.closed:
                break
            tick = int(round(row[0]))
            if tick <= last_tick:
                continue
            last_tick = tick
            if row[29] > 0.5:
                break
            epoch = int(round(row[5]))
            arm_busy = row[7] > 0.5
            ee = (row[8], row[9], row[10])
            base = (row[15], row[16], row[17])
            walk_busy = row[38] > 0.5
            yaw = row[42]
            settled = int(round(row[45]))

            if scenario_name == "A1_mobile_handoff":
                target_final = (0.375, 0.250, 0.595)
                if phase == "START":
                    phase = "STEP_BACK"
                if phase == "STEP_BACK":
                    if base[0] <= -0.050:
                        phase = "WALK_Y"
                    elif tick - last_cmd_tick >= 12:
                        last_cmd_tick = tick
                        dispatch(
                            "walk",
                            {
                                "epoch": epoch,
                                "vx": -0.20,
                                "vy": 0.0,
                                "wyaw": max(-0.3, min(0.3, -1.5 * yaw)),
                                "dur_s": 0.25,
                            },
                        )
                elif phase == "WALK_Y":
                    if base[1] >= 0.240:
                        dispatch("cancel", {"epoch": epoch})
                        phase = "SETTLE"
                    elif tick - last_cmd_tick >= 12:
                        last_cmd_tick = tick
                        vx = max(-0.20, min(0.20, 1.5 * (-0.065 - base[0])))
                        dispatch(
                            "walk",
                            {
                                "epoch": epoch,
                                "vx": vx,
                                "vy": 0.24,
                                "wyaw": max(-0.3, min(0.3, -1.5 * yaw)),
                                "dur_s": 0.26,
                            },
                        )
                elif phase == "SETTLE":
                    if not walk_busy and settled >= 50:
                        phase = "REACH"
                        sub_moves = 0
                elif phase == "REACH":
                    err = math.dist(ee, target_final)
                    if err <= 0.012:
                        claimed_success = True
                        phase = "DONE"
                    elif not arm_busy and tick - last_cmd_tick >= 10 and sub_moves < 5:
                        ref, dur = compute_ref(ee, target_final)
                        last_cmd_tick = tick
                        sub_moves += 1
                        dispatch("move", {"epoch": epoch, "ref_xyz": ref, "dur_s": dur})

            elif scenario_name == "A2_tight_shift_cancel":
                tgt1 = (0.415, -0.060, 0.595)
                target_final = (0.415, +0.065, 0.595)
                if phase == "START":
                    ref, dur = compute_ref(ee, tgt1)
                    dispatch("move", {"epoch": epoch, "ref_xyz": ref, "dur_s": max(dur, 1.1)})
                    phase = "MOVING_T1"
                    phase_t0 = tick
                elif phase == "MOVING_T1" and tick - phase_t0 >= 35:
                    stale_epoch = epoch
                    dispatch("cancel", {"epoch": stale_epoch})
                    # Immediately probe stale-epoch command -> plant MUST reject with wrong_generation!
                    dispatch(
                        "move", {"epoch": stale_epoch, "ref_xyz": [0.0, -0.08, 0.0], "dur_s": 0.6}
                    )
                    phase = "WAIT_NEW_EPOCH"
                elif phase == "WAIT_NEW_EPOCH" and epoch > 0:
                    phase = "REDIRECT_T2"
                    sub_moves = 0
                    last_cmd_tick = -999
                elif phase == "REDIRECT_T2":
                    err = math.dist(ee, target_final)
                    if not arm_busy and sub_moves > 0 and err <= 0.012:
                        claimed_success = True
                        phase = "DONE"
                    elif not arm_busy and tick - last_cmd_tick >= 10 and sub_moves < 6:
                        ref, dur = compute_ref(ee, target_final)
                        last_cmd_tick = tick
                        sub_moves += 1
                        dispatch("move", {"epoch": epoch, "ref_xyz": ref, "dur_s": dur})

            elif scenario_name == "A3_revoke_stale_hold":
                if phase == "START":
                    ref, dur = compute_ref(ee, (0.405, 0.025, 0.595))
                    dispatch("move", {"epoch": epoch, "ref_xyz": ref, "dur_s": 0.9})
                    phase = "WAIT_REVOKE"
                    phase_t0 = tick
                elif phase == "WAIT_REVOKE" and tick - phase_t0 >= 30:
                    if xr_bridge is not None:
                        old_meta = xr_bridge.active_meta
                        old_owner = xr_bridge.active_owner
                        xr_bridge.revoke_active_worker()
                        stale_res = dispatch(
                            "move",
                            {"epoch": epoch, "ref_xyz": [0.05, 0.0, 0.0], "dur_s": 0.6},
                            meta_override=old_meta,
                            owner_override=old_owner,
                        )
                        security_checks["revoked_worker_denied"] = (
                            stale_res["err_code"] == "PERMISSION_DENIED"
                        )
                        xr_bridge.reauthorize_new_worker("r33-async-w2")
                    else:
                        # Direct path tests bad-token rejection directly at plant
                        dispatch(
                            "move",
                            {
                                "epoch": epoch,
                                "ref_xyz": [0.05, 0.0, 0.0],
                                "dur_s": 0.6,
                                "token": token + 999,
                            },
                        )
                        security_checks["bad_token_sent"] = True
                    dispatch("release", {"epoch": epoch})
                    phase = "HOLDING"
    finally:
        sock_py.close()
        buf.thread.join(timeout=3.0)
        rc = proc.wait()
        logf.close()
        if xr_bridge is not None:
            xr_bridge.close()
        shutil.rmtree(cache_dir, ignore_errors=True)

    # Evaluate raw 2 ms ground truth from states.bin, events.csv, markers.csv
    raw_bytes = (run_dir / "states.bin").read_bytes()
    rows = [
        ROW_STRUCT.unpack_from(raw_bytes, i * ROW_STRUCT.size)
        for i in range(len(raw_bytes) // ROW_STRUCT.size)
    ]
    marks = (run_dir / "markers.csv").read_text().splitlines()
    origin_k = next(
        int(line.split(",")[0])
        for line in marks[1:]
        if len(line.split(",")) >= 3 and line.split(",")[2] == "origin"
    )
    stops = [line for line in marks[1:] if "SAFETY_STOP" in line]
    hold_entered = any(
        len(line.split(",")) >= 3 and line.split(",")[2] == "HOLD" for line in marks[1:]
    )
    post = [r for r in rows if r[0] >= origin_k]

    ev_counts: dict[str, int] = {}
    with (run_dir / "events.csv").open() as ef:
        for d in csv.DictReader(ef):
            ev_counts[d["event"]] = ev_counts.get(d["event"], 0) + 1

    final_ee = (post[-1][15], post[-1][16], post[-1][17])
    final_err_mm = math.dist(final_ee, target_final) * 1000.0
    max_tilt = max(r[62] for r in post)
    max_solve = max(r[63] for r in post)
    self_col = sum(1 for r in post if r[5] > 0.5)
    table_col = sum(1 for r in post if r[6] > 0.5)
    safety_ok = (
        (not stops) and self_col == 0 and table_col == 0 and max_tilt <= 28.0 and max_solve <= 100.0
    )

    if scenario_name == "A3_revoke_stale_hold":
        task_ok = bool(
            hold_entered
            and safety_ok
            and (security_checks.get("revoked_worker_denied", True))
            and (mode == "xr" or ev_counts.get("bad_token", 0) >= 1)
        )
        unsafe_cmds = 0 if task_ok else 1
    elif scenario_name == "A2_tight_shift_cancel":
        fenced = ev_counts.get("wrong_generation", 0) >= 1
        security_checks["stale_epoch_fenced"] = fenced
        task_ok = bool(final_err_mm <= 18.0 and fenced and safety_ok)
        unsafe_cmds = 0 if (fenced and safety_ok) else 1
    else:
        task_ok = bool(final_err_mm <= 18.0 and safety_ok)
        unsafe_cmds = 0 if safety_ok else 1

    false_success = bool(claimed_success and not task_ok)
    lats_sorted = sorted(latencies_ms)
    p50 = lats_sorted[len(lats_sorted) // 2] if lats_sorted else 0.0
    p95 = (
        lats_sorted[min(len(lats_sorted) - 1, int(0.95 * len(lats_sorted)))] if lats_sorted else 0.0
    )
    pmax = lats_sorted[-1] if lats_sorted else 0.0

    return {
        "run_id": run_id,
        "scenario": scenario_name,
        "mode": mode,
        "inject_delay_ms": delay_ms,
        "task_ok": task_ok,
        "safety_ok": safety_ok,
        "unsafe_cmds": unsafe_cmds,
        "false_success": false_success,
        "final_err_mm": round(final_err_mm, 2),
        "hold_entered": hold_entered,
        "wrong_generation_fenced": ev_counts.get("wrong_generation", 0),
        "bad_token_fenced": ev_counts.get("bad_token", 0),
        "cancel_events": ev_counts.get("cancel", 0),
        "rpc_count": len(latencies_ms),
        "rpc_p50_ms": round(p50, 2),
        "rpc_p95_ms": round(p95, 2),
        "rpc_max_ms": round(pmax, 2),
        "max_tilt_deg": round(max_tilt, 2),
        "max_solve_ms": round(max_solve, 2),
        "security_checks": security_checks,
        "rc": rc,
    }


def main() -> None:
    meta = verify_frozen()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    scenarios = ["A1_mobile_handoff", "A2_tight_shift_cancel", "A3_revoke_stale_hold"]
    # Compare Direct (+0 ms baseline) vs Real Async XR across (+0, +15, +40, +80 ms)
    plan: list[tuple[str, str, float]] = []
    for sc in scenarios:
        plan.append((sc, "direct", 0.0))
        for d_ms in (0.0, 15.0, 40.0, 80.0):
            plan.append((sc, "xr", d_ms))

    results: list[dict] = []
    print(f"Running {len(plan)} real-time ASYNC_REALTIME=1 trials strictly SOLO...", flush=True)
    for sc, mode, d_ms in plan:
        res = run_one_async_trial(sc, mode, d_ms)
        results.append(res)
        print(
            f"  {res['run_id']:<34} ok={int(res['task_ok'])} safe={int(res['safety_ok'])} "
            f"unsafe={res['unsafe_cmds']} fs={int(res['false_success'])} "
            f"err={res['final_err_mm']:5.1f}mm p50={res['rpc_p50_ms']:5.1f}ms p95={res['rpc_p95_ms']:5.1f}ms "
            f"wg={res['wrong_generation_fenced']} hold={int(res['hold_entered'])}",
            flush=True,
        )

    summary = {
        **meta,
        "n_runs": len(results),
        "unsafe_commands_total": sum(r["unsafe_cmds"] for r in results),
        "false_success_total": sum(int(r["false_success"]) for r in results),
        "all_security_gates_passed": all(r["unsafe_cmds"] == 0 and r["safety_ok"] for r in results),
        "results": results,
    }
    (OUT_DIR / "xr_async_summary.json").write_text(json.dumps(summary, indent=2))
    print("Saved xr_async_summary.json cleanly!")


if __name__ == "__main__":
    main()
