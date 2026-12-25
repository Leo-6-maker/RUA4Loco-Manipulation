"""R18-style RAP and Gateway envelope, coupled only to the same bounded Session API."""

import asyncio
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path


def serve(dispatch, ready, holder):
    root = Path(os.environ["XR27"])
    p = root / "xr-cerebellum/cerebellum"
    sys.path[:0] = [str(root / "rap-runtime/src"), str(p / "platform"), str(p / "robot/src")]
    tmp = tempfile.TemporaryDirectory()
    os.environ["CEREBELLUM_DATA_ROOT"] = os.environ["XRH_RAP_CREDENTIAL_DIR"] = tmp.name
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

    def digest(data):
        return hashlib.sha256(data).hexdigest()

    signatures = [digest(x.DESCRIPTOR.serialized_pb) for x in (ipc, rap_pb2)]
    assert signatures == [
        "459b88260a0773f09fcd1b628616c93664d79f397fa97a2ae11739cf0d9aa434",
        "cc394844a090d06d172555e6ca2ea1aefd0426224435f1e9b2165e48b096603b",
    ]
    Path("xr.json").write_text(
        json.dumps(
            dict(
                signatures=signatures,
                modules={
                    k: digest(Path(sys.modules[k].__file__).read_bytes())
                    for k in [
                        "execution.gateway",
                        "execution.ipc",
                        "rap.runtime",
                        "rap.adapters.mock",
                    ]
                },
            )
        )
    )

    class Endpoint(MockAdapter):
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
                    dict(completion=dict(const="commands_sent"), evidence_id=dict(type="string")),
                    ["completion", "evidence_id"],
                ),
                supported_completions=["commands_sent"],
                release_on_completion=False,
            )
            self.results = {}
            self.retired = False

        def validate(self, targets):
            assert len(targets) == 1 and targets[0]["capability"] == "submit_skill"

        def execute(self, targets, context):
            context.checkpoint()
            a = targets[0]["action"]
            assert (
                not self.retired
                and a["scope"] == "isolated"
                and digest(a["payload"].encode()) == a["sha"]
            )
            assert a["session"] == holder.owner
            req = json.loads(a["payload"])
            assert context.request_id == req["id"] and context.request_id not in self.results
            context.checkpoint()
            self.results[context.request_id] = dispatch(req["tool"], **req["args"])
            return dict(completion="commands_sent", evidence_id="r27-" + context.request_id)

        def stop(self, reason):
            self.retired = True
            super().stop(reason)

    async def main():
        model = Endpoint()
        runtime = Runtime(
            model.capabilities, model, model, devices=model.devices, runtime_id="r27-island"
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
                gw = Gateway(lambda: [address])
                server = Server(gw).start()
                try:
                    worker = server.worker_environment(
                        [address], task_id="r27", expected_sources={address: src}
                    )
                    holder.owner = worker["CEREBELLUM_COMMAND_OWNER"]
                    token = await asyncio.to_thread(
                        server.reserve_worker, holder.owner, with_tokens=True
                    )
                    meta = (
                        ("x-platform-device", address),
                        ("x-platform-owner", holder.owner),
                        ("x-platform-token", worker["CEREBELLUM_COMMAND_TOKEN"]),
                    )
                    with grpc.insecure_channel(server.endpoints[0]) as channel:
                        stub = rpc.MotionStub(channel)

                        def send(key, name, args):
                            raw = json.dumps(
                                dict(id=key, tool=name, args=args), allow_nan=False, sort_keys=True
                            )
                            fields = dict(
                                scope="isolated",
                                session=holder.owner,
                                payload=raw,
                                sha=digest(raw.encode()),
                            )
                            cmd = ipc.ActionInput(
                                request_id=key,
                                sequence=1,
                                targets=[
                                    ipc.ActionTarget(
                                        instance_id="robot",
                                        capability="submit_skill",
                                        action=fields,
                                    )
                                ],
                            )
                            states = []
                            start = time.monotonic_ns()
                            for packet in stub.ExecuteAction(iter([cmd]), metadata=meta, timeout=4):
                                states.append(packet.action.status)
                            with Path("transport.jsonl").open("a") as trace:
                                print(
                                    json.dumps(
                                        dict(
                                            key=key,
                                            tool=name,
                                            start=start,
                                            done=time.monotonic_ns(),
                                            states=states,
                                            entered=key in model.results,
                                        )
                                    ),
                                    file=trace,
                                )
                            assert (
                                states[-1] == "succeeded"
                                and packet.action.result["evidence_id"] == "r27-" + key
                            )
                            return model.results[key]

                        holder.submit = send
                        ready.set()
                        await asyncio.to_thread(holder.stop.wait)
                    failures = await asyncio.to_thread(
                        server.revoke_worker, holder.owner, reservation_token=token
                    )
                    assert not failures and gw.snapshot(address)["reservation"] is None
                    Path("xr_closed").write_text("released\n")
                finally:
                    server.close()
        finally:
            await service.stop(0)
            await runtime.close()

    try:
        asyncio.run(main())
    finally:
        tmp.cleanup()


class Route:
    def __init__(self, dispatch):
        self.stop = threading.Event()
        self.err = None
        self.seq = 0
        ready = threading.Event()

        def worker():
            try:
                serve(dispatch, ready, self)
            except BaseException as exc:
                self.err = exc
                ready.set()

        self.thread = threading.Thread(target=worker, daemon=True)
        self.thread.start()
        assert ready.wait(10)
        if self.err:
            raise self.err

    def send(self, name, args):
        self.seq += 1
        return self.submit("r27-" + str(self.seq), name, args)

    def close(self):
        self.stop.set()
        self.thread.join(8)
        if self.err:
            raise self.err
        assert not self.thread.is_alive()
