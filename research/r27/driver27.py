"""An independent Agent endpoint. Neither inference nor transport runs in the plant."""

import json
import os
import socket
import struct
import subprocess
import time
from pathlib import Path

PACKET = struct.Struct("<11d")
FEED = struct.Struct("<14d")


def run():
    env = os.environ
    cfg = json.loads(Path("scenario.json").read_text())
    out, channel = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    token = cfg["token"]
    with open("wire.jsonl", "x", buffering=1) as log:

        def emit(
            op,
            key,
            version,
            tick=0,
            relative=0,
            z=0.0,
            law=2,
            correction=(0.0, 0.0, 0.0),
            session=token,
        ):
            args = [op, key, version, tick, relative, z, law, *correction, session]
            stamp = time.monotonic_ns()
            out.sendall(PACKET.pack(*args))
            print(json.dumps(dict(tx=args, at=stamp, done=time.monotonic_ns())), file=log)

        client = None
        if cfg.get("agent"):
            from script27 import Script

            client = Script(cfg, emit)
        else:
            for i, (tick, z) in enumerate(zip(cfg["at"], cfg["goals_mm"], strict=True)):
                if cfg["silent"] and i:
                    break
                emit(
                    1,
                    i + 1,
                    1,
                    tick,
                    int(i > 0 and cfg.get("relative", False)),
                    z * 0.001,
                    cfg["law"] if i else cfg.get("first", 2),
                    cfg["correction"] if i else [0] * 3,
                )
        cmd = [
            env["EXE"],
            env["SCENE"],
            env["TASK"],
            str(Path.cwd() / "cache"),
            env["URDF"],
            env["PH"],
            env["SHIFT"],
            env["DURATION"],
        ]
        with subprocess.Popen(
            cmd,
            env={**env, "CHANNEL": str(channel.fileno()), "TOKEN": str(token)},
            pass_fds=[channel.fileno()],
        ) as proc:
            channel.close()
            out.settimeout(3 + int(not cfg["paced"]) * 20 + 12)
            with Path("feed.bin").open("xb") as record:
                while data := out.recv(FEED.size):
                    row = FEED.unpack(data)
                    record.write(data)
                    if client:
                        client.observe(row)
            assert proc.wait() == 0
        out.close()
        if client:
            client.finish()


if __name__ == "__main__":
    run()
