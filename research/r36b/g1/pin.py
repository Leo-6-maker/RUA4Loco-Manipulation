"""Fail closed at the XR boundary until the joint tree binds the reviewed A implementation."""

import inspect
import re
import sys
from pathlib import Path

from research.r35b.b2.intake import digest, load, require

from ..allocation import ROOT
from ..policy import H2Plugin
from .interface import TOTAL, VERSION

PIN = ROOT / "reports/r36_joint/selector.json"
REJECTED_V1 = "ccff4b01fd915f930f1a6473ce95b8f4941cc1c0"


def check(h2):
    require(
        type(h2) is H2Plugin and h2.fixture is False and h2.max_wait == TOTAL,
        "no XR selector fixture",
    )
    h2.validate()
    fn = h2.select
    require(
        fn.__name__ == fn.__qualname__ == "select"
        and fn.__module__.startswith("research.r36a.")
        and tuple(inspect.signature(fn).parameters) == ("view",),
        "unreviewed selector",
    )
    require(PIN.is_file() and PIN == PIN.resolve(), "missing joint pin")
    lock = load(PIN)
    require(
        set(lock)
        == {"contract", "commit", "fixture_commit", "manifest_sha256", "module", "files", "config"}
        and lock["contract"] == VERSION
        and lock["module"] == fn.__module__
        and lock["commit"] != REJECTED_V1
        and lock["fixture_commit"] != REJECTED_V1
        and all(re.fullmatch("[a-f0-9]{40}", lock[k]) for k in ("commit", "fixture_commit"))
        and re.fullmatch("[a-f0-9]{64}", lock["manifest_sha256"])
        and type(lock["config"]) is dict
        and lock["config"]
        and type(lock["files"]) is dict
        and "research/r36a/g1/contract_v2.py" in lock["files"],
        "wrong selector lock",
    )
    for rel, sha in lock["files"].items():
        path = ROOT / rel
        require(
            path == path.resolve()
            and path.is_relative_to(ROOT / "research/r36a")
            and path.is_file()
            and digest(path) == sha,
            "changed A dependency",
        )
    module = sys.modules[fn.__module__]
    source = Path(inspect.getfile(fn)).resolve()
    expected = fn.__module__.replace(".", "/") + ".py"
    require(
        source == ROOT / expected
        and module.select is fn
        and fn.__globals__ is vars(module)
        and lock["files"].get(expected) == h2.source_sha256,
        "wrong selector instance",
    )
    # Bind the running function body, not just a disk file next to a substituted object.
    compiled = compile(source.read_bytes(), fn.__code__.co_filename, "exec", dont_inherit=True)
    require(fn.__code__ in compiled.co_consts, "mutated selector code")
    return digest(PIN)
