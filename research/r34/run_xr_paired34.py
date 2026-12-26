"""Stage 3B: Paired Direct vs. Real Upstream XR-Harness Hosting on Identical R34 H1 Script & Skills.

Runs strictly SOLO inside /home/leon/.cache/rua-r18-v2/xrenv/bin/python (Python 3.12 + grpcio +
pinned upstream XR-Harness commit 6865484ca739228f814a6a1485e0d66db23846c5) against frozen Go2-X5
testbed34 using the EXACT SAME EqualSkillDecisionController (H1) from research/r34/policies34.py.

Explicitly separates transport/hosting semantics from physical delivery performance across 12 runs:
  A. Synchronous Paired Equivalence (6 runs):
     F1_nominal, F2_borderline_offset_nudge, F8_midgap_floor_drop x {Direct, XR-Hosted}
     Verifies bit-exact states.bin parity when ALL non-noop skills (walk, move, grip, cancel, release)
     flow end-to-end through Gateway + IPC Server + RAP Runtime + gRPC!
  B. Real-Time Async Wall-Clock Hosting (ASYNC_REALTIME=1, 4 runs):
     F1_nominal x {Direct +0ms, XR +0ms, Direct +40ms, XR +40ms}
     Measures live gRPC hosting latency (p50/p95/max ms) and physical delivery without pausing physics!
  C. Live Mid-Carry Worker Revocation & Safe HOLD (2 runs: Sync + Async):
     Revokes active XR worker mid-carry -> verifies gRPC PERMISSION_DENIED blocks unauthorized dispatch
     -> re-authorizes new worker -> dispatches OP_RELEASE (HOLD) -> 0 unsafe commands, 0 false successes.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

R34_DIR = Path("/home/leon/projects/rua-sys0-r34-decision/research/r34")
sys.path.insert(0, str(R34_DIR))

from common34 import (  # noqa: E402
    CMD_STRUCT,
    EXE,
    FEED_STRUCT,
    OUT_ROOT,
    SCENE_TWO_STATION,
    TASK,
    URDF,
    ensure_cache_template,
    sha256_file,
    verify_frozen_integrity,
)
from dev_calibrate34 import R34_FAMILY_SPECS  # noqa: E402
from evaluator34 import evaluate_r34_episode  # noqa: E402
from policies34 import EqualSkillDecisionController  # noqa: E402
from run_confirm34 import verify_protocol_lock  # noqa: E402

XR_ROOT = Path("/home/leon/.cache/rua-r18-v2/xr")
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

OUT_DIR = OUT_ROOT / "xr_paired34"
OP_NAMES = {1: "move", 2: "cancel", 3: "grip", 4: "release", 5: "walk"}


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def verify_xr_pin() -> dict[str, Any]:
    sigs = [sha256_bytes(x.DESCRIPTOR.serialized_pb) for x in (ipc, rap_pb2)]
    assert sigs == [
        "459b88260a0773f09fcd1b628616c93664d79f397fa97a2ae11739cf0d9aa434",
        "cc394844a090d06d172555e6ca2ea1aefd0426224435f1e9b2165e48b096603b",
    ], f"XR proto mismatch: {sigs}"
    return {
        "xr_commit": "6865484ca739228f814a6a1485e0d66db23846c5",
        "proto_signatures": sigs,
    }


def pkt_to_skill_args(pkt: tuple[float, ...]) -> tuple[str, dict[str, Any]]:
    op = int(round(pkt[0]))
    tool = OP_NAMES[op]
    return tool, {
        "pkt": [float(x) for x in pkt],
        "cid": int(round(pkt[1])),
        "epoch": int(round(pkt[2])),
    }


class SocketDispatcher34:
    """Thread-safe dispatcher sending 12-double testbed34 packets directly over UNIX SEQPACKET socket."""

    def __init__(self, sock: socket.socket, inject_delay_ms: float = 0.0) -> None:
        self.sock = sock
        self.inject_delay_ms = inject_delay_ms
        self.lock = threading.Lock()
        self.call_count = 0
        self.tool_counts: dict[str, int] = {}

    def dispatch_pkt(self, tool: str, pkt: tuple[float, ...]) -> bool:
        if self.inject_delay_ms > 0.0:
            time.sleep(self.inject_delay_ms / 1000.0)
        raw = CMD_STRUCT.pack(*pkt)
        with self.lock:
            self.call_count += 1
            self.tool_counts[tool] = self.tool_counts.get(tool, 0) + 1
            try:
                self.sock.sendall(raw)
                return True
            except OSError:
                return False


class XRHostBridge34:
    """Real upstream XR-Harness (6865484ca) bridged to testbed34 for R34 H1 skills."""

    def __init__(self, dispatcher: SocketDispatcher34) -> None:
        self.dispatcher = dispatcher
        self.stop_evt = threading.Event()
        self.ready_evt = threading.Event()
        self.err: BaseException | None = None
        self.rpc_latencies_ms: list[float] = []
        self.active_owner = ""
        self.active_token = ""
        self.active_meta: tuple[tuple[str, str], ...] = ()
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

        class Go2X5R34Endpoint(MockAdapter):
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
                assert a["scope"] == "r34_go2x5_equal_skill"
                assert sha256_bytes(a["payload"].encode()) == a["sha"]
                assert a["session"] == bridge.active_owner
                req = json.loads(a["payload"])
                assert context.request_id == req["id"]
                pkt = tuple(float(x) for x in req["args"]["pkt"])
                disp.dispatch_pkt(req["tool"], pkt)
                return dict(completion="commands_sent", evidence_id="r34-" + context.request_id)

            def stop(self, reason) -> None:
                self.retired = True
                super().stop(reason)

        model = Go2X5R34Endpoint()
        self._model = model
        runtime = Runtime(
            model.capabilities,
            model,
            model,
            devices=model.devices,
            runtime_id="r34-go2x5-equal-skill",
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
                    self._mint_worker_sync("r34-w1")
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

    def _mint_worker_sync(self, task_id: str) -> tuple[str, str, tuple[tuple[str, str], ...]]:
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

    def revoke_active_worker(self) -> dict[str, Any]:
        owner = self.active_owner
        tok = self.active_token
        failures = self._server.revoke_worker(owner, reservation_token=tok)
        return {"revoked_owner": owner, "failures": list(failures)}

    def reauthorize_new_worker(self, task_id: str = "r34-w2") -> dict[str, Any]:
        self._model.retired = False
        owner, _, _ = self._mint_worker_sync(task_id)
        return {"new_owner": owner}

    def send_rpc(
        self,
        req_id: str,
        tool: str,
        args: dict[str, Any],
        *,
        meta_override=None,
        owner_override=None,
    ) -> dict[str, Any]:
        owner = owner_override or self.active_owner
        meta = meta_override or self.active_meta
        raw = json.dumps(dict(id=req_id, tool=tool, args=args), allow_nan=False, sort_keys=True)
        fields = dict(
            scope="r34_go2x5_equal_skill",
            session=owner,
            payload=raw,
            sha=sha256_bytes(raw.encode()),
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


class LiveFeedBuffer34:
    """Continuously drains 52-double 100 Hz telemetry frames from live ASYNC_REALTIME=1 testbed34."""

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


def _lat_stats(vals: list[float]) -> dict[str, float]:
    if not vals:
        return {"count": 0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}
    s = sorted(vals)
    return {
        "count": len(s),
        "p50_ms": round(s[len(s) // 2], 3),
        "p95_ms": round(s[min(len(s) - 1, int(len(s) * 0.95))], 3),
        "max_ms": round(s[-1], 3),
    }


def run_paired_episode(
    run_id: str,
    fam_name: str,
    fam_spec: dict[str, Any],
    *,
    transport: str,  # "direct" or "xr"
    async_rt: bool,
    delay_ms: float = 0.0,
    revoke_midcarry: bool = False,
) -> dict[str, Any]:
    run_dir = OUT_DIR / "runs" / run_id
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    cache_dir = run_dir / "cache"
    shutil.copytree(ensure_cache_template(), cache_dir)

    sc = {
        "id": run_id,
        "scenario_key": f"XR34_{fam_name}",
        "family": fam_name,
        "seed_idx": 0,
        "phase": 0,
        "shift": 0,
        "arm": "H1",
        "obs_mode": "oracle",
        "init_grip": 0.044,
        **fam_spec,
    }
    if revoke_midcarry:
        sc["expect_refusal"] = True
    (run_dir / "scenario.json").write_text(json.dumps(sc, indent=2))
    dist_file = run_dir / "disturbances.txt"
    dist_file.write_text("\n".join(sc["disturbances"]) + "\n")

    # Deterministic token shared across Direct/XR pairs for exact bit parity in sync mode!
    token = int(hashlib.sha256(f"{fam_name}_H1_xr34".encode()).hexdigest()[:7], 16)
    public_cfg = dict(sc["public_task"], arm="H1", duration_ticks=sc["duration_ticks"])
    ctrl = EqualSkillDecisionController(public_cfg, token)

    sock_py, sock_cpp = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    env = dict(
        os.environ,
        R34_ISLAND="1",
        CHANNEL=str(sock_cpp.fileno()),
        TOKEN=str(token),
        OCS2_CODEGEN_DIR=str(cache_dir),
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
    if async_rt:
        env["ASYNC_REALTIME"] = "1"

    disp = SocketDispatcher34(sock_py, inject_delay_ms=delay_ms)
    xr = XRHostBridge34(disp) if transport == "xr" else None
    req_seq = 0
    revoke_evidence: dict[str, Any] = {}
    revoked_done = False

    cmd = [
        str(EXE),
        str(SCENE_TWO_STATION),
        str(TASK),
        str(cache_dir),
        str(URDF),
        str(sc["phase"]),
        str(sc["shift"]),
        str(sc["duration_ticks"]),
        str(dist_file),
        str(sc["init_grip"]),
    ]

    t0 = time.monotonic()
    safety_stop_seen = False
    with (run_dir / "plant.log").open("wb") as logf:
        proc = subprocess.Popen(
            cmd, cwd=run_dir, env=env, pass_fds=[sock_cpp.fileno()], stdout=logf, stderr=logf
        )
        sock_cpp.close()
        try:
            if not async_rt:
                sock_py.settimeout(60.0)
                while True:
                    raw = sock_py.recv(FEED_STRUCT.size)
                    if not raw:
                        break
                    row = FEED_STRUCT.unpack(raw)
                    if row[29] > 0.5:
                        safety_stop_seen = True
                        ctrl.on_safety_stop(row)
                        break
                    tick = int(round(row[0]))
                    if (
                        revoke_midcarry
                        and not revoked_done
                        and xr is not None
                        and ctrl.phase == "WALK_EXEC"
                        and ctrl.walk_is_carry
                        and tick >= 1050
                    ):
                        revoked_done = True
                        old_owner, old_meta = xr.active_owner, xr.active_meta
                        rev_info = xr.revoke_active_worker()
                        req_seq += 1
                        ctrl.cid += 1
                        denied = xr.send_rpc(
                            f"rev-{req_seq}",
                            "walk",
                            {
                                "pkt": [
                                    5.0,
                                    float(ctrl.cid),
                                    float(row[5]),
                                    0.15,
                                    0.0,
                                    0.0,
                                    0.28,
                                    0.0,
                                    float(token),
                                    0.0,
                                    0.0,
                                    0.0,
                                ]
                            },
                            meta_override=old_meta,
                            owner_override=old_owner,
                        )
                        reauth = xr.reauthorize_new_worker("r34-w2-hold")
                        reply = ctrl._abort_hold(tick, int(round(row[5])), "xr_worker_revoked_hold")
                        req_seq += 1
                        tool, args = pkt_to_skill_args(reply)
                        hold_res = xr.send_rpc(f"hold-{req_seq}", tool, args)
                        revoke_evidence = {
                            "tick": tick,
                            "revoke": rev_info,
                            "denied_err_code": denied["err_code"],
                            "reauth": reauth,
                            "hold_rpc_err": hold_res["err_code"],
                        }
                        continue

                    reply = ctrl.step(row)
                    op = int(round(reply[0]))
                    if op == 0:
                        sock_py.sendall(CMD_STRUCT.pack(*reply))
                    elif transport == "xr" and xr is not None:
                        req_seq += 1
                        tool, args = pkt_to_skill_args(reply)
                        res = xr.send_rpc(f"r34-{req_seq}", tool, args)
                        assert res["err_code"] == "", f"XR RPC failed: {res}"
                    else:
                        tool, _ = pkt_to_skill_args(reply)
                        disp.dispatch_pkt(tool, reply)
            else:
                feed = LiveFeedBuffer34(sock_py)
                last_tick = -1
                while not feed.closed:
                    row = feed.wait_next(last_tick, timeout=2.0)
                    if row is None:
                        break
                    tick = int(round(row[0]))
                    if tick <= last_tick:
                        continue
                    last_tick = tick
                    if row[29] > 0.5:
                        safety_stop_seen = True
                        ctrl.on_safety_stop(row)
                        break
                    if (
                        revoke_midcarry
                        and not revoked_done
                        and xr is not None
                        and ctrl.phase == "WALK_EXEC"
                        and ctrl.walk_is_carry
                        and tick >= 1050
                    ):
                        revoked_done = True
                        old_owner, old_meta = xr.active_owner, xr.active_meta
                        rev_info = xr.revoke_active_worker()
                        req_seq += 1
                        ctrl.cid += 1
                        denied = xr.send_rpc(
                            f"rev-{req_seq}",
                            "walk",
                            {
                                "pkt": [
                                    5.0,
                                    float(ctrl.cid),
                                    float(row[5]),
                                    0.15,
                                    0.0,
                                    0.0,
                                    0.28,
                                    0.0,
                                    float(token),
                                    0.0,
                                    0.0,
                                    0.0,
                                ]
                            },
                            meta_override=old_meta,
                            owner_override=old_owner,
                        )
                        reauth = xr.reauthorize_new_worker("r34-w2-hold")
                        reply = ctrl._abort_hold(tick, int(round(row[5])), "xr_worker_revoked_hold")
                        req_seq += 1
                        tool, args = pkt_to_skill_args(reply)
                        hold_res = xr.send_rpc(f"hold-{req_seq}", tool, args)
                        revoke_evidence = {
                            "tick": tick,
                            "revoke": rev_info,
                            "denied_err_code": denied["err_code"],
                            "reauth": reauth,
                            "hold_rpc_err": hold_res["err_code"],
                        }
                        continue

                    reply = ctrl.step(row)
                    op = int(round(reply[0]))
                    if op == 0:
                        continue
                    tool, args = pkt_to_skill_args(reply)
                    if transport == "xr" and xr is not None:
                        req_seq += 1
                        xr.send_rpc(f"r34-{req_seq}", tool, args)
                    else:
                        disp.dispatch_pkt(tool, reply)
        except (EOFError, ConnectionResetError, BrokenPipeError):
            pass
        finally:
            if xr is not None:
                xr.close()
            sock_py.close()
        rc = proc.wait()

    rep = ctrl.summary()
    rep.update(
        {
            "rc": rc,
            "wall_s": round(time.monotonic() - t0, 3),
            "safety_stop_seen": safety_stop_seen,
            "transport": transport,
            "async_realtime": async_rt,
            "inject_delay_ms": delay_ms,
            "skill_dispatch_count": disp.call_count,
            "tool_counts": disp.tool_counts,
            "xr_rpc_latency": _lat_stats(xr.rpc_latencies_ms if xr is not None else []),
            "revoke_evidence": revoke_evidence,
        }
    )
    (run_dir / "agent_report.json").write_text(json.dumps(rep, indent=2))
    ev = evaluate_r34_episode(run_dir)
    ev.update(
        {
            "transport": transport,
            "async_realtime": async_rt,
            "inject_delay_ms": delay_ms,
            "skill_dispatch_count": disp.call_count,
            "tool_counts": disp.tool_counts,
            "xr_rpc_latency": rep["xr_rpc_latency"],
            "states_sha256": sha256_file(run_dir / "states.bin"),
            "revoke_evidence": revoke_evidence,
        }
    )
    (run_dir / "eval.json").write_text(json.dumps(ev, indent=2))
    return ev


def main() -> None:
    verify_frozen_integrity()
    proto_sha = verify_protocol_lock()
    xr_pin = verify_xr_pin()
    ensure_cache_template()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    fam_map = dict(R34_FAMILY_SPECS)
    results: list[dict[str, Any]] = []

    print(
        f"[SYS0-R34 XR-PAIRED SOLO] XR commit={xr_pin['xr_commit'][:10]} | PROTOCOL={proto_sha[:12]}",
        flush=True,
    )

    # Part A: Synchronous paired equivalence (6 runs)
    sync_pairs: list[dict[str, Any]] = []
    for fam in ("F1_nominal", "F2_borderline_offset_nudge", "F8_midgap_floor_drop"):
        d_ev = run_paired_episode(
            f"sync_{fam}_direct", fam, fam_map[fam], transport="direct", async_rt=False
        )
        x_ev = run_paired_episode(
            f"sync_{fam}_xr", fam, fam_map[fam], transport="xr", async_rt=False
        )
        results.extend([d_ev, x_ev])
        bit_exact = d_ev["states_sha256"] == x_ev["states_sha256"]
        sync_pairs.append(
            {
                "family": fam,
                "bit_exact_states": bit_exact,
                "direct_sha": d_ev["states_sha256"][:16],
                "xr_sha": x_ev["states_sha256"][:16],
            }
        )
        print(
            f"  [SYNC] {fam:<28} bit_exact={bit_exact} | direct_ok={int(d_ev['physical_success'] or d_ev['refusal_correct'])} "
            f"xr_ok={int(x_ev['physical_success'] or x_ev['refusal_correct'])} | skills={x_ev['skill_dispatch_count']} "
            f"xr_p50={x_ev['xr_rpc_latency']['p50_ms']:.2f}ms",
            flush=True,
        )

    # Part B: Async Wall-Clock (ASYNC_REALTIME=1) Direct vs XR at +0ms & +40ms (4 runs)
    for delay_ms in (0.0, 40.0):
        for tr in ("direct", "xr"):
            ev = run_paired_episode(
                f"async_F1_nominal_{tr}_{int(delay_ms)}ms",
                "F1_nominal",
                fam_map["F1_nominal"],
                transport=tr,
                async_rt=True,
                delay_ms=delay_ms,
            )
            results.append(ev)
            print(
                f"  [ASYNC +{int(delay_ms):2d}ms] {tr:<6} ok={int(ev['physical_success'])} safe={int(ev['safety_ok'])} "
                f"err={ev['final_xy_err_mm']:5.1f}mm t={ev['completion_s']:4.1f}s skills={ev['skill_dispatch_count']} "
                f"p50={ev['xr_rpc_latency']['p50_ms']:.2f}ms p95={ev['xr_rpc_latency']['p95_ms']:.2f}ms",
                flush=True,
            )

    # Part C: Live mid-carry gRPC worker revocation -> PERMISSION_DENIED -> re-auth -> HOLD (2 runs)
    for is_async in (False, True):
        tag = "async" if is_async else "sync"
        ev = run_paired_episode(
            f"revoke_{tag}_F1_xr",
            "F1_nominal",
            fam_map["F1_nominal"],
            transport="xr",
            async_rt=is_async,
            revoke_midcarry=True,
        )
        results.append(ev)
        print(
            f"  [REVOKE {tag:<5}] ref={int(ev['refusal_correct'])} safe={int(ev['safety_ok'])} fs={int(ev['false_success'])} "
            f"denied={ev['revoke_evidence'].get('denied_err_code')} hold_err='{ev['revoke_evidence'].get('hold_rpc_err')}'",
            flush=True,
        )

    summary = {
        "protocol_sha256": proto_sha,
        "xr_pin": xr_pin,
        "n_episodes": len(results),
        "sync_bit_exact_all": all(p["bit_exact_states"] for p in sync_pairs),
        "sync_pairs": sync_pairs,
        "runs": results,
    }
    (OUT_DIR / "summary.json").write_text(json.dumps(summary, indent=2))
    print(f"\nSaved XR paired study summary ({len(results)} runs) -> {OUT_DIR / 'summary.json'}")


if __name__ == "__main__":
    main()
