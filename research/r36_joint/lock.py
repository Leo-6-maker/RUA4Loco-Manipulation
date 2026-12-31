"""Bind the joint runtime to the two independently checked Git inputs."""

import ast
import hashlib
import inspect
from functools import lru_cache
from pathlib import Path
from types import CodeType

from research.r35b.b2.intake import digest, load, require, same
from research.r35b.b2.provider import _pinned
from research.r36b.allocation import ROOT, allocations
from research.r36b.g1 import environment, pin
from research.r36b.policy import H2Plugin
from research.r36b.runtime import request_for

REPORT = ROOT / "reports/r36_joint"
LOCK = REPORT / "lock.json"
SOURCE = "35e31efac8c53ba626f01133b00249f3f5c6e8a57661ec1e46f5c190ff84bfa6"
SELECTOR = "ad5d953938a5489bd654554112753dab061862d68b3f9a56bd2a01f6e029ccd6"
ENVIRONMENT = "97c438312914e9091c19c0d0def95589499abe2c4853796e658f48bb64855958"
B_ENV = ROOT / "reports/r36b/g1/environment.json"


def sources():
    path = REPORT / "sources.json"
    require(digest(path) == SOURCE and digest(pin.PIN) == SELECTOR, "source or selector pin")
    s = load(path)
    for rel, ref in s["imports"].items():
        p = ROOT / rel
        require(p.resolve() == p and digest(p) == ref["sha256"], "foreign source")
        raw = p.read_bytes()
        blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        require(blob == ref["git_blob"], "wrong Git blob")
    return s


@lru_cache(maxsize=8)
def _declarations(path, data):
    return compile(data, str(path), "exec", dont_inherit=True), ast.parse(data).body


def _body(ns, scope, node, code):
    parts = [v for v in code.co_consts if isinstance(v, CodeType) and v.co_name == node.name]
    require(len(parts) == 1, "ambiguous function")
    value = vars(scope).get(node.name)
    if isinstance(node, ast.ClassDef):
        require(isinstance(value, type) and value.__module__ == ns["__name__"], "foreign class")
        for sub in node.body:
            if isinstance(sub, ast.FunctionDef):
                _body(ns, value, sub, parts[0])
        return
    defaults = tuple(ast.literal_eval(d) for d in node.args.defaults) or None
    kw = {
        k.arg: ast.literal_eval(v)
        for k, v in zip(node.args.kwonlyargs, node.args.kw_defaults, strict=True)
        if v is not None
    } or None
    require(
        inspect.isfunction(value)
        and value.__globals__ is ns
        and value.__code__ == parts[0]
        and value.__qualname__ == parts[0].co_qualname
        and value.__name__ == node.name
        and same(value.__defaults__, defaults)
        and same(value.__kwdefaults__, kw),
        "unreviewed live function",
    )


def _live(module, expected=None):
    """Same-file siblings and mutated defaults must fail just like external stubs."""
    src = Path(module.__file__).resolve()
    expect = expected or ROOT / (module.__name__.replace(".", "/") + ".py")
    require(src == expect, "foreign import root")
    code, body = _declarations(src, src.read_bytes())
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            _body(vars(module), module, node, code)
        if isinstance(node, (ast.AnnAssign, ast.Assign)):
            target = node.target if isinstance(node, ast.AnnAssign) else node.targets[0]
            if not isinstance(target, ast.Name):
                continue
            try:
                literal = ast.literal_eval(node.value)
            except (TypeError, ValueError):
                continue
            require(same(vars(module)[target.id], literal), "parameter drift")


def _frozen():
    common, policy = (_pinned(k) for k in ("common34", "policies34"))
    for m in (common, policy):
        _live(m, ROOT / "research/r34" / (m.__name__ + ".py"))
    for key, val in vars(policy).items():
        if not key.startswith("__") and hasattr(common, key):
            require(val is getattr(common, key), "common binding")
    require(same(common.GAIN_XYZ.tolist(), [4.2, 3.6, 1.45]), "common gain")
    for arm in ("B1", "H1"):
        spec = policy.POLICY_SPECS[arm]
        require((spec.arm, spec.decision, spec.skill) == (arm, arm[0], "G1"), "wrong baseline")


def plugin(cell):
    request_for(cell)
    _frozen()
    if cell["policy"] != "H2":
        return None
    meta = sources()
    from research.r36a.g1 import contract_v2 as contract
    from research.r36a.g1 import selector_h2_v2 as impl

    _live(contract)
    _live(impl)
    spec = load(pin.PIN)
    require(
        same(
            dict(
                impl.PARAMS_V2,
                v2_field_table=contract.V2_FIELD_TABLE,
                selector_dependencies=spec["files"],
                external_runtime_dependencies=[],
            ),
            spec["config"],
        ),
        "live H2 configuration mismatch",
    )
    for key, val in vars(impl).items():
        if not key.startswith("__") and hasattr(contract, key):
            require(val is getattr(contract, key), "contract binding")
    source = meta["imports"]["research/r36a/g1/selector_h2_v2.py"]["sha256"]
    h = H2Plugin(impl.select, source, 18, False)
    require(pin.check(h) == SELECTOR, "wrong H2")
    return h


def describe():
    from research.r36b.g1.provider import Common
    from research.r36b.runtime import fingerprint

    design = allocations()
    names = {}
    for cell in design[:5]:
        req = request_for(cell)
        m = Common(req, cell["policy"], h2=plugin(cell))
        names[cell["arm"]] = dict(policy=m.identity(), scheduler=cell["scheduler"])
    code = {
        str(p.relative_to(ROOT)): digest(p) for p in (ROOT / "research/r36_joint").rglob("*.py")
    }
    return dict(
        schema="rua.r36.j1.lock.v1",
        sources=sources(),
        policy=load(pin.PIN),
        selector_sha256=SELECTOR,
        source_map_sha256=SOURCE,
        environment_sha256=ENVIRONMENT,
        modules=code,
        identities=names,
        allocation_sha256=fingerprint(design),
        count=160,
        transport="xr",
        deadline=4200,
        tick_hz=100,
        origin="(2300+shift)*5//2",
        primary_steps=[20900, 21000],
        approval_path="reports/audit_r36/J1_APPROVAL.json",
        conditional_runner="scripts/r36_j1_gate.py",
        conditional_path="origin/main:reports/audit_r36/J1_CONDITIONAL.json",
        grant_included=False,
    )


def verify():
    """No grant or launch side effects. Return the SHA of the reviewed lock bytes."""
    require(same(load(LOCK), describe()), "joint lock mismatch")
    require(
        digest(B_ENV) == ENVIRONMENT and same(load(B_ENV), environment.snapshot()), "host drift"
    )
    return digest(LOCK)
