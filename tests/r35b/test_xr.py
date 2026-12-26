"""Transport fault fixtures. No SDK import, server startup or physical actions."""

import ast
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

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
