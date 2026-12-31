"""R35-B optional loopback XR-Harness adapter, including a version-isolated SDK worker.

The Runtime process is the exclusive owner of the plant socket and credential.
The RAP endpoint can request dispatch of exactly the pending command. It must
receive the Runtime's send result before it can return commands_sent. No API in
this module attests that the plant applied the command or achieved an effect.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.metadata
import json
import math
import os
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

REVISION = "6865484ca739228f814a6a1485e0d66db23846c5"
# Fingerprint of the local R18 sparse archive, not a reconstruction of the Git tree.
ARCHIVE = "0caf81ea6931dc8dbb6611bca34296f0698f37a0d687cf17985a4e354c884a68"
PINNED = {
    "execution.gateway": "672d6df58370c7dce12c2bee9a3354856f5b5b99b1752a7b0ecf5815fe5fb520",
    "execution.ipc": "6a087827faeb659dc1daae6c5cdea8048876c7e7b27577e39e7cdbd647024e59",
    "rap.runtime": "7250f19c7ca3fd35658ec46b77e89ad4e07721e8453d5f0e99d76ac9ed389032",
    "rap.adapters.mock": "5410cb9c9cc80af1369f447f1ab683ede60a1f34b02374b46a1c66980f8dba85",
    "cerebellum_robot.gateway_pb2": "4d5ec7abd1a1b98193f902efbec5d7075982e7556c23d05acb0819c339d97103",
}
DESCRIPTORS = [
    "459b88260a0773f09fcd1b628616c93664d79f397fa97a2ae11739cf0d9aa434",
    "cc394844a090d06d172555e6ca2ea1aefd0426224435f1e9b2165e48b096603b",
]
OPS = {1: "move", 2: "cancel", 3: "grip", 4: "release", 5: "walk"}


class XRFailure(RuntimeError):
    """No confirmed transport success. Reconcile any possible dispatch before recovery."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _put(pipe: socket.socket, **msg) -> None:
    buf = json.dumps(msg, allow_nan=False, separators=(",", ":")).encode()
    if pipe.send(buf) != len(buf):
        raise XRFailure("incomplete IPC message")


def _get(pipe: socket.socket) -> dict:
    data, _, flags, _ = pipe.recvmsg(65536)
    if not data or flags & socket.MSG_TRUNC:
        raise XRFailure("missing or truncated IPC message")
    msg = json.loads(data)
    if not isinstance(msg, dict):
        raise XRFailure("invalid IPC message")
    if msg.get("kind") == "error":
        raise XRFailure(f"XR child failed ({msg['reason']})")
    return msg


def _request(packet: bytes) -> dict:
    if len(packet) != 96:
        raise ValueError("expected 12 doubles")
    fields = struct.unpack("<12d", packet)
    if not all(map(math.isfinite, fields)) or not all(x.is_integer() for x in fields[:3]):
        raise ValueError("invalid skill packet")
    op, cid, epoch = map(int, fields[:3])
    if op not in OPS or cid <= 0 or epoch < 0:
        raise ValueError("invalid command identity or opcode")
    # Never forward the plant credential to the child, gRPC stack or evidence.
    redacted = packet[:64] + bytes(8) + packet[72:]
    return dict(
        cid=cid, epoch=epoch, tool=OPS[op], payload_sha256=_sha(redacted), payload=redacted.hex()
    )


def _confirm(trace: dict) -> None:
    error = trace["err_code"]
    if error == "PERMISSION_DENIED" and not trace["attempted"]:
        raise PermissionError("PERMISSION_DENIED")
    if error == "DEADLINE_EXCEEDED":
        raise TimeoutError("XR RPC deadline exceeded")
    if (
        error
        or len(trace["states"]) < 2
        or any(s != "running" for s in trace["states"][:-1])
        or trace["states"][-1] != "succeeded"
        or trace["terminal"] != "succeeded"
        or not trace["sent"]
    ):
        raise XRFailure(error or "unconfirmed dispatch")
    if not trace["correlated"] or trace["completion"] != "commands_sent":
        raise XRFailure("terminal receipt does not match request")


class XRHost:
    """One task per context. Submit only active commands, never synchronous noops."""

    def __init__(self, send: Callable[[bytes], bool]):
        self._send = send
        self._lock = threading.RLock()
        self._process = None
        self._pipe = None
        self._failed = False
        self._revoked = False
        self._seen = set()
        self.owner = ""
        self.denied = False
        self.evidence = {
            "session": uuid.uuid4().hex,
            "owners": [],
            "requests": [],
            "transitions": [],
        }

    def __enter__(self):
        if self._process is not None or self._failed:
            raise XRFailure("session already used")
        default = Path.home() / ".cache/rua-r18-v2"
        root = Path(os.environ.get("RUA_XR_ROOT", default / "xr")).resolve()
        python = os.environ.get("RUA_XR_PYTHON", str(default / "xrenv/bin/python"))
        self._pipe, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self._pipe.settimeout(20)
        try:
            with child:
                cmd = [
                    python,
                    "-I",
                    "-B",
                    str(Path(__file__).resolve()),
                    str(child.fileno()),
                    str(root),
                ]
                env = {
                    k: os.environ[k]
                    for k in ("PATH", "TMPDIR", "LANG", "LC_ALL")
                    if k in os.environ
                }
                env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", NO_PROXY="127.0.0.1")
                self._process = subprocess.Popen(
                    cmd,
                    pass_fds=[child.fileno()],
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                )
            msg = _get(self._pipe)
            if msg["kind"] != "ready":
                raise XRFailure("host not ready")
            self._pipe.settimeout(12)
            self.evidence["upstream"] = msg["upstream"]
            self._record_owner(msg["owner"])
            return self
        except BaseException:
            self.close()
            raise

    def _record_owner(self, value):
        if not value or value in self.evidence["owners"]:
            raise XRFailure("owner generation was reused")
        self.evidence["owners"].append(value)
        self.owner = value

    def _require_open(self):
        if self._pipe is None or self._failed:
            raise XRFailure("session closed or unresolved")

    def _transition(self, action: str):
        with self._lock:
            self._require_open()
            if self._revoked != (action == "reauthorize"):
                raise XRFailure("invalid ownership transition")
            self._failed = True
            _put(self._pipe, kind=action)
            item = _get(self._pipe)
            self.evidence["transitions"].append(item)
            if item["kind"] != action or not item["ok"]:
                raise XRFailure("owner transition failed")
            if action == "reauthorize":
                self._record_owner(item["owner"])
            elif item["owner"] != self.owner:
                raise XRFailure("revoked wrong owner")
            self._revoked = action == "revoke"
            self._failed = False
            return item

    def revoke(self):
        """Drop the current authorization, retaining the old client for a denial test."""
        return self._transition("revoke")

    def reauthorize(self):
        return self._transition("reauthorize")

    def submit(self, packet: bytes) -> bool:
        # Imported only by the RUA parent. The isolated SDK interpreter does
        # not need this package.
        from rua.harness.receipts import Withdrawn

        local_veto = None
        with self._lock:
            self._require_open()
            request = _request(packet)
            if request["cid"] in self._seen:
                raise XRFailure("command already attempted in session")
            self._seen.add(request["cid"])
            request_id = f"r35b-{self.evidence['session']}-{request['cid']}"
            request.update(request_id=request_id, owner=self.owner)
            trace = {k: v for k, v in request.items() if k != "payload"}
            trace.update(
                attempted=False,
                sent=False,
                err_code="unresolved",
                states=[],
                terminal="",
                completion="",
                correlated=False,
                start_ns=time.monotonic_ns(),
            )
            self.evidence["requests"].append(trace)
            self._failed = True
            try:
                _put(self._pipe, kind="submit", request=request)
                item = _get(self._pipe)
                if item["kind"] == "dispatch":
                    if self._revoked or item["request"] != request:
                        _put(self._pipe, kind="send_result", sent=False)
                        raise XRFailure("unauthorized or mismatched dispatch")
                    trace["attempted"] = True
                    trace["dispatch_ns"] = time.monotonic_ns()
                    try:
                        trace["sent"] = self._send(packet) is True
                    except Withdrawn as exc:
                        local_veto = exc
                        trace["local_veto"] = str(exc)
                    except Exception as exc:
                        trace["send_error"] = type(exc).__name__
                    trace["send_end_ns"] = time.monotonic_ns()
                    if local_veto:
                        _put(self._pipe, kind="send_result", sent=False, withdrawn=True)
                    else:
                        _put(self._pipe, kind="send_result", sent=trace["sent"])
                    item = _get(self._pipe)
                if item["kind"] != "result" or item["request_id"] != request_id:
                    raise XRFailure("invalid result envelope")
                for key in (
                    "err_code",
                    "states",
                    "terminal",
                    "completion",
                    "correlated",
                    "latency_ms",
                ):
                    trace[key] = item[key]
                if (
                    local_veto
                    and not trace["sent"]
                    and not trace["err_code"]
                    and trace["terminal"] == "succeeded"
                    and trace["completion"] == "withdrawn"
                    and trace["correlated"]
                    and len(trace["states"]) >= 2
                    and all(st == "running" for st in trace["states"][:-1])
                    and trace["states"][-1:] == ["succeeded"]
                ):
                    self._failed = False
                    raise local_veto
                _confirm(trace)
            except PermissionError:
                self.denied = True
                self._failed = not self._revoked
                raise
            finally:
                trace["end_ns"] = time.monotonic_ns()
            self._failed = False
            return True

    def close(self):
        with self._lock:
            if self._pipe is None:
                return
            self._pipe.close()
            self._pipe = None
            if self._process is not None:
                try:
                    rc = self._process.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                    self._process.wait()
                    raise XRFailure("XR child shutdown timeout") from None
                self.evidence["child_rc"] = rc
                if rc:
                    raise XRFailure("XR child did not exit cleanly")

    def __exit__(self, exc_type, exc, tb):
        self.close()


def _archive(root: Path) -> dict:
    files = [f for f in sorted(root.rglob("*")) if f.suffix in {".proto", ".py"} and f.is_file()]
    digest = _sha(
        "".join(
            f"{_sha(p.read_bytes())}  {p.relative_to(root).as_posix()}\n" for p in files
        ).encode()
    )
    if digest != ARCHIVE:
        raise XRFailure("sparse XR archive not pinned")
    return dict(
        revision_claim=REVISION,
        sparse_sha256=digest,
        files=len(files),
        revision_proof="R18/R32 fingerprints and sparse archive; Git history not attested",
    )


def _loaded(root: Path, ipc, rap_pb2) -> dict:
    signatures = [_sha(x.DESCRIPTOR.serialized_pb) for x in (ipc, rap_pb2)]
    if signatures != DESCRIPTORS:
        raise XRFailure("XR descriptor mismatch")
    names = list(PINNED) + [
        "rap.model",
        "rap.server",
        "rap.client",
        "rap.protocol.rap_pb2",
        "cerebellum_robot.gateway_pb2_grpc",
        "cerebellum_robot.rap_bindings",
    ]
    loaded = {}
    for name in names:
        path = Path(sys.modules[name].__file__).resolve()
        if not path.is_relative_to(root):
            raise XRFailure("XR provenance mismatch")
        loaded[name] = _sha(path.read_bytes())
    if any(loaded[name] != digest for name, digest in PINNED.items()):
        raise XRFailure("XR module mismatch")
    return dict(
        modules=loaded,
        descriptors=signatures,
        python=sys.version.split()[0],
        versions={p: importlib.metadata.version(p) for p in ("grpcio", "protobuf", "numpy")},
    )


def _session(pipe, server, src, addr, model, ipc, grpc, rpc, provenance):
    def mint(sequence):
        worker = server.worker_environment(
            [addr], task_id=f"r35b-{sequence}", expected_sources={addr: src}
        )
        owner = worker["CEREBELLUM_COMMAND_OWNER"]
        meta = (
            ("x-platform-device", addr),
            ("x-platform-owner", owner),
            ("x-platform-token", worker["CEREBELLUM_COMMAND_TOKEN"]),
        )
        return owner, meta, server.reserve_worker(owner, with_tokens=True)

    generation = 1
    owner, meta, reservation = mint(generation)
    with grpc.insecure_channel(
        server.endpoints[0], options=(("grpc.enable_retries", 0),)
    ) as channel:
        stub = rpc.MotionStub(channel)
        _put(pipe, kind="ready", owner=owner, upstream=provenance)
        while True:
            if not pipe.recv(1, socket.MSG_PEEK):
                return
            command = _get(pipe)
            kind = command["kind"]
            if kind == "revoke":
                failures = server.revoke_worker(owner, reservation_token=reservation)
                _put(pipe, kind=kind, owner=owner, ok=not failures)
            elif kind == "reauthorize":
                generation += 1
                owner, meta, reservation = mint(generation)
                model.retired = False
                _put(pipe, kind=kind, owner=owner, ok=True)
            elif kind == "submit":
                request = command["request"]
                model.pending = request
                try:
                    _rpc(pipe, stub, ipc, grpc, meta, request)
                finally:
                    model.pending = None
            else:
                raise XRFailure("unknown session operation")


def _rpc(pipe, stub, ipc, grpc, meta, req):
    request_id = req["request_id"]
    body = json.dumps(req, sort_keys=True, allow_nan=False)
    fields = dict(scope="r35b", session=req["owner"], payload=body, sha=_sha(body.encode()))
    target = ipc.ActionTarget(instance_id="robot", capability="submit_skill", action=fields)
    msg = ipc.ActionInput(request_id=request_id, sequence=1, targets=[target])
    states = []
    error, completion = "", ""
    valid = True
    start = time.monotonic_ns()
    try:
        for event in stub.ExecuteAction(iter([msg]), metadata=meta, timeout=6.0):
            action = event.action
            states.append(action.status)
            valid &= action.request_id == request_id and not action.error
            if action.status == "succeeded":
                completion = action.result["completion"] if "completion" in action.result else ""
                valid &= (
                    event.type == "completed"
                    and "evidence_id" in action.result
                    and action.result["evidence_id"] == request_id
                )
    except grpc.RpcError as exc:
        error = exc.code().name
    _put(
        pipe,
        kind="result",
        request_id=request_id,
        states=states,
        terminal=states[-1] if states else "",
        err_code=error,
        correlated=valid,
        completion=completion,
        latency_ms=(time.monotonic_ns() - start) / 1e6,
    )


async def _child(pipe: socket.socket, root: Path):
    provenance = _archive(root)
    base = root / "xr-cerebellum/cerebellum"
    sys.path[:0] = [str(root / "rap-runtime/src"), str(base / "platform"), str(base / "robot/src")]
    import grpc
    from cerebellum_robot import gateway_pb2 as ipc
    from cerebellum_robot import gateway_pb2_grpc as rpc
    from cerebellum_robot.rap_bindings import declaration_bindings
    from execution.gateway import Gateway
    from execution.ipc import Server
    from rap.adapters.mock import MockAdapter
    from rap.client import Client
    from rap.model import dictionary, object_schema
    from rap.protocol import rap_pb2
    from rap.runtime import Runtime
    from rap.server import start_server

    provenance.update(_loaded(root, ipc, rap_pb2))

    class Endpoint(MockAdapter):
        """Keep upstream read declarations; the only write is our actual dispatch handshake."""

        def __init__(self):
            super().__init__()
            self.retired = False
            self.pending = None
            self.capabilities = [c for c in self.capabilities if c.access == "read"]
            fields = {key: dict(type="string") for key in ("scope", "session", "payload", "sha")}
            self._add(
                "robot",
                "submit_skill",
                "action",
                object_schema(fields, fields),
                object_schema(
                    dict(
                        completion=dict(type="string", enum=["commands_sent", "withdrawn"]),
                        evidence_id=dict(type="string"),
                    ),
                    ["completion", "evidence_id"],
                ),
                supported_completions=["commands_sent", "withdrawn"],
                release_on_completion=False,
            )

        def validate(self, targets):
            if (
                len(targets) != 1
                or targets[0]["capability"] != "submit_skill"
                or targets[0]["instance_id"] != "robot"
            ):
                raise ValueError("unsupported write")

        def execute(self, targets, context):
            context.checkpoint()
            fields = targets[0]["action"]
            req = json.loads(fields["payload"])
            if (
                self.retired
                or req != self.pending
                or fields["scope"] != "r35b"
                or fields["session"] != req["owner"]
                or _sha(fields["payload"].encode()) != fields["sha"]
                or context.request_id != req["request_id"]
            ):
                raise XRFailure("invalid owner, request or payload")
            _put(pipe, kind="dispatch", request=req)
            result = _get(pipe)
            # Completion here certifies the outcome of the dispatch RPC.
            # A local veto must never claim a command was sent. Treating it
            # as a backend failure would retire the entire RAP endpoint.
            if result == dict(kind="send_result", sent=False, withdrawn=True):
                return dict(completion="withdrawn", evidence_id=context.request_id)
            if result != dict(kind="send_result", sent=True):
                raise XRFailure("plant send not confirmed")
            return dict(completion="commands_sent", evidence_id=context.request_id)

        def stop(self, reason):
            self.retired = True
            super().stop(reason)

    model = Endpoint()
    runtime = Runtime(
        model.capabilities, model, model, devices=model.devices, runtime_id="r35b-go2x5"
    )
    service, port = await start_server(runtime, bind="127.0.0.1:0")
    address = f"127.0.0.1:{port}"
    try:
        async with Client(address) as client:
            desc = await client.describe()
            src = dict(
                pin=dict(rap_addr=address, runtime_id=desc.runtime_id),
                bindings=declaration_bindings(dictionary(desc), {("robot", "submit_skill")}),
            )
            server = Server(Gateway(lambda: [address])).start()
            try:
                await asyncio.to_thread(
                    _session, pipe, server, src, address, model, ipc, grpc, rpc, provenance
                )
            finally:
                await asyncio.to_thread(server.close)
    finally:
        await service.stop(0)
        await runtime.close()


if __name__ == "__main__":
    with socket.socket(fileno=int(sys.argv[1])) as link, tempfile.TemporaryDirectory() as data:
        os.environ.update(CEREBELLUM_DATA_ROOT=data, XRH_RAP_CREDENTIAL_DIR=data, HOME=data)
        try:
            asyncio.run(_child(link, Path(sys.argv[2])))
        except Exception as exc:
            _put(link, kind="error", reason=type(exc).__name__)
