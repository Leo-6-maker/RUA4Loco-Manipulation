"""Transport fault fixtures. No SDK import, server startup or physical actions."""

import ast
import hashlib
import json
import runpy
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

LEGACY = Path(__file__).resolve().parents[2] / "research/r34/run_xr_paired34.py"


def _historical_calls():
    # Extract individual pure expressions. Never execute the launcher or its cleanup path.
    tree = ast.parse(LEGACY.read_text(encoding="utf-8"))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
    ]


def test_r34_endpoint_claims_commands_sent_after_failed_socket_write():
    tree = ast.parse(LEGACY.read_text(encoding="utf-8"))
    endpoint = next(
        n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "Go2X5R34Endpoint"
    )
    execute = next(
        n for n in endpoint.body if isinstance(n, ast.FunctionDef) and n.name == "execute"
    )
    dispatches = []
    namespace = {
        "disp": SimpleNamespace(dispatch_pkt=lambda *args: dispatches.append(args) or False),
        "json": json,
        "bridge": SimpleNamespace(active_owner="worker"),
        "sha256_bytes": lambda buf: hashlib.sha256(buf).hexdigest(),
    }
    exec(compile(ast.Module(body=[execute], type_ignores=[]), str(LEGACY), "exec"), namespace)
    payload = json.dumps(dict(id="one", tool="walk", args={"pkt": [5.0] + [0.0] * 11}))
    action = dict(
        scope="r34_go2x5_equal_skill",
        payload=payload,
        sha=hashlib.sha256(payload.encode()).hexdigest(),
        session="worker",
    )
    response = namespace["execute"](
        SimpleNamespace(retired=False),
        [{"action": action}],
        SimpleNamespace(request_id="one", checkpoint=lambda: None),
    )
    assert len(dispatches) == 1
    assert response["completion"] == "commands_sent"  # Historical false transport success.


def test_r34_async_loop_discards_transport_failure():
    # Run the one unassigned RPC expression from the async loop with a local fault stub.
    (call,) = [c for c in _historical_calls() if c.func.attr == "send_rpc"]
    seen = []

    def fail(*args):
        seen.append(args)
        return {"err_code": "DEADLINE_EXCEEDED", "states": []}

    expr = ast.Module(body=[ast.Expr(value=call)], type_ignores=[])
    env = {"xr": SimpleNamespace(send_rpc=fail), "req_seq": 1, "tool": "walk", "args": {}}
    exec(compile(ast.fix_missing_locations(expr), str(LEGACY), "exec"), env)
    assert seen == [("r34-1", "walk", {})]
    assert "res" not in env


def _isolated_host(monkeypatch, send, *, receipt=None, dispatch=True, corrupt=False):
    """Exercise the parent-side handshake with an in-memory transport double."""
    adapter = runpy.run_path(str(LEGACY.parents[1] / "r35b/xr.py"))
    host = adapter["XRHost"](send)
    host._pipe = object()
    host._record_owner("w1")
    messages = []
    results = []

    def put(_pipe, **message):
        messages.append(message)
        if message["kind"] != "submit":
            return
        req = message["request"]
        if dispatch:
            results.append(
                dict(kind="dispatch", request={**req, "owner": "other"} if corrupt else req)
            )
        terminal = dict(
            kind="result",
            request_id=req["request_id"],
            err_code="",
            states=["running", "succeeded"],
            terminal="succeeded",
            completion="commands_sent",
            correlated=True,
            latency_ms=0.25,
        )
        results.append({**terminal, **(receipt or {})})

    monkeypatch.setitem(host.submit.__globals__, "_put", put)
    monkeypatch.setitem(host.submit.__globals__, "_get", lambda _pipe: results.pop(0))
    return host, messages, adapter["XRFailure"]


def _command(cid=7, credential=42):
    return struct.pack("<12d", 5, cid, 1, 0.02, 0.01, 0, 0.3, 0, credential, 0, 0, 0)


def test_two_stage_receipt_does_not_expose_plant_credentials(monkeypatch):
    sent = []
    host, messages, failure = _isolated_host(monkeypatch, lambda data: sent.append(data) or True)
    assert host.submit(_command())
    assert sent == [_command()]
    assert bytes.fromhex(messages[0]["request"]["payload"]) == _command(credential=0)
    assert "payload" not in host.evidence["requests"][0]
    assert messages[-1] == {"kind": "send_result", "sent": True}
    with pytest.raises(failure):
        host.submit(_command())
    assert sent == [_command()]


@pytest.mark.parametrize(
    "send", [lambda _: False, lambda _: None, lambda _: (_ for _ in ()).throw(OSError())]
)
def test_failed_dispatch_rejects_even_a_successful_rpc(monkeypatch, send):
    host, messages, failure = _isolated_host(monkeypatch, send)
    with pytest.raises(failure):
        host.submit(_command())
    assert messages[-1] == {"kind": "send_result", "sent": False}
    assert not host.evidence["requests"][0]["sent"]


@pytest.mark.parametrize(
    "receipt",
    [
        {"err_code": "DEADLINE_EXCEEDED"},
        {"err_code": "UNAVAILABLE"},
        {"states": ["running"]},
        {"states": ["running", "failed"]},
        {"states": ["running", "cancelled"]},
        {"completion": "accepted"},
        {"correlated": False},
        {"request_id": "unbound"},
        {"terminal": "failed"},
    ],
)
def test_uncertain_or_failed_rpc_fences_dispatch(monkeypatch, receipt):
    sent = []
    host, _, failure = _isolated_host(
        monkeypatch, lambda packet: sent.append(packet) or True, receipt=receipt
    )
    with pytest.raises((failure, TimeoutError)):
        host.submit(_command())
    with pytest.raises(failure):
        host.submit(_command(8))
    assert sent == [_command()]
    assert host.evidence["requests"][0]["sent"] is True


@pytest.mark.parametrize("corrupt", [True, False])
def test_disallow_mismatched_request_or_missing_send(monkeypatch, corrupt):
    host, _, failure = _isolated_host(
        monkeypatch, lambda _: pytest.fail("unexpected write"), dispatch=corrupt, corrupt=corrupt
    )
    with pytest.raises(failure):
        host.submit(_command())


def test_denied_rpc_does_not_send(monkeypatch):
    host, _, _ = _isolated_host(
        monkeypatch,
        lambda _: pytest.fail("old write"),
        dispatch=False,
        receipt=dict(err_code="PERMISSION_DENIED", states=[], terminal="", completion=""),
    )
    host._revoked = True
    with pytest.raises(PermissionError):
        host.submit(_command())
    assert host.denied
    assert not host.evidence["requests"][0]["attempted"]


@pytest.mark.parametrize(
    "prefix", [["running", "running"], ["running", "succeeded"], ["failed", "running"]]
)
def test_progress_is_not_a_second_terminal(monkeypatch, prefix):
    host, _, failure = _isolated_host(
        monkeypatch, lambda _: True, receipt={"states": prefix + ["succeeded"]}
    )
    if set(prefix) == {"running"}:
        assert host.submit(_command())
    else:
        with pytest.raises(failure):
            host.submit(_command())
