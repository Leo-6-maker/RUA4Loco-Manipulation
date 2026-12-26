"""B1.3 CPU-only loopback. Default: inspect saved evidence. --probe: isolated real SDK."""

import argparse
import hashlib
import json
import os
import runpy
import socket
import struct
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = Path.home() / ".cache/rua-r18-v2"
PUBLIC = ROOT / "reports/r35b/b13/sdk.json"
OLD = ROOT / "reports/r35b/b1/xr_veto.json"
ADAPTER = Path(__file__).with_name("xr.py")
ISLAND = ADAPTER.with_name("xr_veto_probe.py")
WIRE = struct.Struct("<12d")
BASE = "dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77"
SDK = "6865484ca739228f814a6a1485e0d66db23846c5"
OLD_SHA = "2e6fa2176cba6f03b1fbd298ec6bbd545a3aa8450c6045754ed949ba568ebd88"
ISLAND_SHA = "2a5d688883624a6d97377afe337baccfae767790809cd86f12ada77558561fa9"
CASES = ("legacy_failure", "withdrawal_and_stop", "dispatch_false", "lost_ack", "lost_request")


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(buf):
    return hashlib.sha256(buf).hexdigest()


def prior():
    raw = OLD.read_bytes()
    require(sha(raw) == OLD_SHA, "historical evidence")
    return json.loads(raw)["attempts"]


def archived_adapter(text):
    """Restore only the old adapter, and require the exact archived byte digest."""
    pre = text.index("                    if local_veto:")
    post = text.index("                    item = _get(self._pipe)", pre)
    text = (
        text[:pre]
        + '                    _put(self._pipe, kind="send_result", sent=trace["sent"])\n'
        + text[post:]
    )
    pre = text.index('                    and trace["terminal"] == "succeeded"')
    post = text.index("                ):", pre)
    text = (
        text[:pre]
        + """                    and trace["terminal"] == "failed"
                    and trace["states"][-1:] == ["failed"]
"""
        + text[post:]
    )
    pre = text.index(
        '                    dict(\n                        completion=dict(type="string"'
    )
    post = text.index('                    ["completion", "evidence_id"],', pre)
    text = (
        text[:pre]
        + '                    dict(completion=dict(const="commands_sent"), evidence_id=dict(type="string")),\n'
        + text[post:]
    )
    text = text.replace(
        'supported_completions=["commands_sent", "withdrawn"]',
        'supported_completions=["commands_sent"]',
    )
    pre = text.index("            # Completion here certifies")
    post = text.index('                raise XRFailure("plant send not confirmed")', pre)
    text = (
        text[:pre]
        + '            if result.get("kind") != "send_result" or result.get("sent") is not True:\n'
        + text[post:]
    )
    raw = text.encode()
    require(sha(raw) == prior()[0]["adapter_sha256"], "old adapter mismatch")
    return raw


def isolation():
    """Reuse the locked veto probe's namespace mounts and restrict its command to this file."""
    require(
        Path.cwd() == ROOT and sha(ISLAND.read_bytes()) == ISLAND_SHA, "untrusted isolation setup"
    )
    match = subprocess.run(
        ["pgrep", "-x", "testbed.*|rl_sim_mujoco|go2_x5_ocs2_nod|mujoco|plant3.*"],
        stdout=subprocess.DEVNULL,
    )
    require(match.returncode == 1, "legacy process or occupancy unknown")
    setup = runpy.run_path(str(ISLAND))["INNER"]
    old = "exec .venv/bin/python -I -B research/r35b/xr_veto_probe.py --inner"
    require(setup.count(old) == 1, "entry mismatch")
    command = setup.replace(old, "exec .venv/bin/python -I -B research/r35b/b13_sdk.py --inner")
    env = dict(
        PATH="/usr/bin:/usr/sbin:/bin",
        HOME=str(Path.home()),
        LANG="C.UTF-8",
        TMPDIR="/tmp",
        RUA_HOST_NET=os.readlink("/proc/self/ns/net"),
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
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
            command,
        ],
        env,
    )


def guard():
    require(
        os.readlink("/proc/self/ns/net") != os.environ["RUA_HOST_NET"]
        and socket.if_nameindex() == [(1, "lo")],
        "network",
    )
    require(set(os.listdir("/dev")) == {"zero", "null", "shm", "random", "urandom"}, "devices")
    require(all(os.statvfs(p).f_flag & os.ST_RDONLY for p in (ROOT, CACHE)), "read-only")
    require(
        not any(
            k in os.environ
            for k in ("CHANNEL", "TOKEN", "ROS_MASTER_URI", "RUA_XR_PYTHON", "RUA_XR_ROOT")
        ),
        "environment",
    )
    sys.path[:0] = [str(ROOT / "src"), str(ROOT)]


def arm(cid):
    return WIRE.pack(1, cid, 1, 0, 0, 0.01, 0.5, 0, 0, 0, 0, 0)


def withdrawal(adapter):
    from rua.harness.receipts import Withdrawn

    callbacks = []
    sink = []

    def callback(raw):
        cid = int(WIRE.unpack(raw)[1])
        callbacks.append(cid)
        if cid == 1:
            raise Withdrawn("arm_busy")
        sink.append(cid)
        return True

    with adapter["XRHost"](callback) as host:
        try:
            host.submit(arm(1))
        except Withdrawn as exc:
            require(str(exc) == "arm_busy", "reason")
        else:
            raise ValueError("missing withdrawal")
        try:
            require(host.submit(arm(2)) is True, "fresh action")
        except adapter["XRFailure"]:
            return dict(xr=host.evidence, callbacks=callbacks, memory=sink, second="failed")
        host.revoke()
        try:
            host.submit(arm(3))
        except PermissionError as exc:
            require(str(exc) == "PERMISSION_DENIED" and host.denied, "denial")
        else:
            raise ValueError("old owner accepted")
        host.reauthorize()
        require(host.submit(WIRE.pack(2, 4, 1, *([0] * 9))) is True, "new owner stop")
    return dict(xr=host.evidence, callbacks=callbacks, memory=sink, second="sent")


def dispatch_false(adapter):
    with adapter["XRHost"](lambda _packet: False) as host:
        try:
            host.submit(arm(1))
        except adapter["XRFailure"]:
            pass
        else:
            raise ValueError("false socket success")
    return dict(xr=host.evidence, memory=[])


def relay(parent, child, case):
    """Observe one true IPC transaction. Drop a whole datagram and close the link."""
    transcript = []

    def message(src, dst, kind):
        data, _, flags, _ = src.recvmsg(65536)
        require(data and not flags & socket.MSG_TRUNC, "truncated relay")
        msg = json.loads(data)
        require(msg["kind"] == kind, "unexpected message")
        transcript.append(
            dict(kind=kind, sha256=sha(data), forwarded=dst is not None, ns=time.monotonic_ns())
        )
        if dst is not None:
            require(dst.send(data) == len(data), "relay send")
        return msg

    with parent, child:
        if case == "lost_request":
            message(parent, None, "submit")
            return transcript, None
        message(parent, child, "submit")
        message(child, parent, "dispatch")
        require(message(parent, child, "send_result")["sent"] is True, "missing memory send")
        dropped = message(child, None, "result")
        return transcript, dropped


def recover():
    """Read the journal in a new interpreter. Never import the SDK in the recovery path."""
    from rua.harness.receipts import Journal, Unresolved

    params = json.load(sys.stdin)
    folder = Path(params["directory"])
    require(
        folder.resolve().parent == Path("/tmp") and folder.name.startswith("b13-"),
        "probe directory",
    )
    file = folder / "journal.sqlite"
    before = sha(file.read_bytes())
    journal = Journal(file, params["session"])
    blocked = []

    def forbidden():
        raise AssertionError("non-idempotent retry")

    try:
        journal.db.execute("PRAGMA query_only=ON")
        no_events = journal.reconcile([])
        found = journal.reconcile(params["memory"])
        require(
            found == journal.reconcile(params["memory"]) and not found[1], "unstable reconciliation"
        )
        journal.db.execute("PRAGMA query_only=OFF")
        # Pure admission checks only. No transport and no actuator is attached.
        for cid in (11, 12):
            try:
                journal.issue(
                    WIRE.unpack(arm(cid)), owner=params["owner"], epoch=1, tick=2, send=forbidden
                )
            except Unresolved as exc:
                blocked.append(str(exc))
            else:
                raise ValueError("unexpected retry permission")
        after = journal.entries()
    finally:
        journal.close()
    require(sha(file.read_bytes()) == before, "journal was changed")
    print(
        json.dumps(
            dict(
                before=no_events[0],
                after=found[0],
                journal=after,
                blocked=blocked,
                unchanged_sha256=before,
            )
        )
    )


def loss(adapter, case, directory):
    from rua.harness.receipts import Journal

    memory = []

    def sink(raw):
        require(raw == arm(11), "unexpected sink request")
        memory.append(
            dict(
                id=11,
                event="submit",
                epoch=1,
                accepted=True,
                scope="memory_only",
                sha256=sha(raw),
                ns=time.monotonic_ns(),
            )
        )
        return True

    with adapter["XRHost"](sink) as host, ThreadPoolExecutor(max_workers=1) as pool:
        sdk = host._pipe
        host._pipe, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        host._pipe.settimeout(12)
        other.settimeout(12)
        relay_result = pool.submit(relay, other, sdk, case)
        journal = Journal(directory / "journal.sqlite", host.evidence["session"])
        try:
            journal.issue(
                WIRE.unpack(arm(11)),
                owner=host.owner,
                epoch=1,
                tick=1,
                send=lambda: host.submit(arm(11)),
            )
        except adapter["XRFailure"] as exc:
            require(str(exc) == "missing or truncated IPC message", "missing EOF")
        else:
            raise ValueError("missing transport failure")
        finally:
            journal.close()
        frames, dropped = relay_result.result()
    data = dict(
        directory=str(directory), owner=host.owner, session=host.evidence["session"], memory=memory
    )
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--recover"],
        text=True,
        input=json.dumps(data),
        capture_output=True,
        timeout=15,
        check=True,
    )
    return dict(
        xr=host.evidence,
        memory=memory,
        relay=frames,
        dropped=dropped,
        restart=json.loads(result.stdout),
    )


def verify(result):
    old, new = prior()
    require(
        result["base"] == BASE and result["physical_starts"] == result["physical_writes"] == 0,
        "physical scope",
    )
    require(
        result["old_adapter"] == old["adapter_sha256"]
        and result["adapter"] == new["adapter_sha256"],
        "adapter pin",
    )
    require(
        "error" not in result and result["kind"] == "real_sdk_loopback_memory_only",
        "incomplete run",
    )
    require(result["probe"] == sha(Path(__file__).read_bytes()), "probe version")
    cases = result["cases"]
    require(list(cases) == list(CASES), "missing or reordered case")
    require(len({c["xr"]["session"] for c in cases.values()}) == len(CASES), "session reuse")
    for name, c in cases.items():
        xr = c["xr"]
        require(
            xr["child_rc"] == 0
            and xr["upstream"] == new["xr"]["upstream"]
            and xr["upstream"]["revision_claim"] == SDK,
            "SDK provenance",
        )
        requests = xr["requests"]
        for req in requests:
            cid = req["cid"]
            require(
                req["request_id"] == f"r35b-{xr['session']}-{cid}" and req["owner"] in xr["owners"],
                "ownership or session",
            )
            raw = WIRE.pack(2, 4, 1, *([0] * 9)) if cid == 4 else arm(cid)
            require(req["payload_sha256"] == sha(raw) and req["epoch"] == 1, "payload")
            if req["terminal"]:
                states = req["states"]
                require(
                    len(states) >= 2
                    and all(s == "running" for s in states[:-1])
                    and states[-1] == req["terminal"],
                    "RPC states",
                )
        if name == "legacy_failure":
            require(
                c["callbacks"] == [1] and c["second"] == "failed" and not c["memory"],
                "legacy outcome",
            )
            require(
                [(r["cid"], r["attempted"], r["terminal"], r["sent"]) for r in requests]
                == [(1, True, "failed", False), (2, False, "failed", False)],
                "old failure",
            )
        elif name == "withdrawal_and_stop":
            require(
                c["callbacks"] == [1, 2, 4] and c["memory"] == [2, 4] and c["second"] == "sent",
                "corrected outcome",
            )
            require([r["cid"] for r in requests] == [1, 2, 3, 4], "sequence")
            veto, fresh, denied, stop = requests
            require(
                veto.get("local_veto") == "arm_busy"
                and not veto["sent"]
                and veto["completion"] == "withdrawn",
                "false ACK",
            )
            require(
                not denied["attempted"]
                and not denied["sent"]
                and denied["err_code"] == "PERMISSION_DENIED",
                "post-fence write",
            )
            require(
                veto["owner"] == fresh["owner"] == denied["owner"] != stop["owner"]
                and stop["tool"] == "cancel",
                "stop authority",
            )
            require(
                xr["transitions"]
                == [
                    dict(kind="revoke", owner=denied["owner"], ok=True),
                    dict(kind="reauthorize", owner=stop["owner"], ok=True),
                ],
                "owner transition",
            )
            require(
                all(
                    r["correlated"] and not r["err_code"] and r["terminal"] == "succeeded"
                    for r in (veto, fresh, stop)
                )
                and all(r["sent"] and r["completion"] == "commands_sent" for r in (fresh, stop)),
                "confirmed callbacks",
            )
        elif name == "dispatch_false":
            (r,) = requests
            require(
                r["attempted"]
                and not r["sent"]
                and r["terminal"] == "failed"
                and not r["completion"]
                and not c["memory"],
                "false dispatch",
            )
        else:
            require(bool(c["memory"]) == (name == "lost_ack"), "loss classification")
            verify_loss(c)


def verify_loss(case):
    xr = case["xr"]
    (req,) = xr["requests"]
    delivered = bool(case["memory"])
    require(
        req["cid"] == 11
        and req["sent"] == req["attempted"] == delivered
        and req["err_code"] == "unresolved"
        and not req["terminal"],
        "transport outcome",
    )
    expected = (
        [("submit", True), ("dispatch", True), ("send_result", True), ("result", False)]
        if delivered
        else [("submit", False)]
    )
    require(
        [(r["kind"], r["forwarded"]) for r in case["relay"]] == expected, "lost packet boundary"
    )
    if delivered:
        (item,) = case["memory"]
        terminal = case["dropped"]
        require(
            terminal["request_id"] == req["request_id"]
            and terminal["terminal"] == "succeeded"
            and terminal["correlated"]
            and terminal["completion"] == "commands_sent"
            and not terminal["err_code"],
            "not an actual terminal",
        )
        require(
            sha(json.dumps(terminal, separators=(",", ":")).encode())
            == case["relay"][-1]["sha256"],
            "dropped result digest",
        )
        require(
            item["sha256"] == req["payload_sha256"]
            and item["scope"] == "memory_only"
            and case["relay"][1]["ns"] <= item["ns"] <= case["relay"][2]["ns"],
            "memory evidence",
        )
    else:
        require(case["dropped"] is None, "spurious acknowledgement")
    recovery = case["restart"]
    (entry,) = recovery["journal"]
    require(
        entry["state"] == "unknown"
        and entry["session"] == xr["session"]
        and entry["owner"] == req["owner"]
        and entry["request"] == 11,
        "non-persistent unknown",
    )
    require(
        entry["digest"] == sha(json.dumps(list(WIRE.unpack(arm(11)))).encode())
        and entry["epoch"] == req["epoch"]
        and entry["op"] == "submit",
        "unknown ownership",
    )
    require(recovery["blocked"] == ["unknown", "session fenced"], "unfenced replay")
    for phase, inbox in (("before", []), ("after", case["memory"])):
        (row,) = recovery[phase]
        require(
            row
            == {
                **entry,
                "received": bool(inbox),
                "application": inbox[0] if inbox else None,
                "disposition": "received" if inbox else "unknown",
            },
            "reconciliation",
        )


def execute():
    current = ADAPTER.read_bytes()
    require(sha(current) == prior()[1]["adapter_sha256"], "unexpected adapter source")
    old = archived_adapter(current.decode())
    module = runpy.run_path(str(ADAPTER))
    result = dict(
        base=BASE,
        kind="real_sdk_loopback_memory_only",
        old_adapter=sha(old),
        adapter=sha(current),
        probe=sha(Path(__file__).read_bytes()),
        journal=sha((ROOT / "src/rua/harness/receipts.py").read_bytes()),
        physical_starts=0,
        physical_writes=0,
        cases={},
    )
    cases = result["cases"]
    try:
        with tempfile.TemporaryDirectory(prefix="b13-", dir="/tmp") as folder:
            restored = Path(folder) / "legacy_xr.py"
            restored.write_bytes(old)
            cases["legacy_failure"] = withdrawal(runpy.run_path(str(restored)))
        cases["withdrawal_and_stop"] = withdrawal(module)
        cases["dispatch_false"] = dispatch_false(module)
        for case in ("lost_ack", "lost_request"):
            with tempfile.TemporaryDirectory(prefix="b13-", dir="/tmp") as folder:
                cases[case] = loss(module, case, Path(folder))
        verify(result)
    except Exception as exc:
        result["error"] = type(exc).__name__
        raise
    finally:
        print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    mode = args.add_mutually_exclusive_group()
    mode.add_argument("--probe", action="store_true")
    mode.add_argument("--inner", action="store_true", help=argparse.SUPPRESS)
    mode.add_argument("--recover", action="store_true", help=argparse.SUPPRESS)
    opts = args.parse_args()
    if opts.probe:
        isolation()
    elif opts.inner or opts.recover:
        guard()
        recover() if opts.recover else execute()
    else:
        verify(json.loads(PUBLIC.read_bytes()))
        print("B1.3: 5 SDK cases, 0 physical writes, 2 unknowns remain fenced.")
