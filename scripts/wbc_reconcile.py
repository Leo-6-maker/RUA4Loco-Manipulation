"""One outer-layer cache identity counterexample, no consumption of a new slot."""

from pathlib import Path

from run_wbc_harness import cmd
from wbc_cache import cache_check, collect, identity, prior
from wbc_ledger import (
    PINS,
    ROOT,
    WS,
    check,
    log,
    native,
    need,
    provider,
    read,
    record,
    sha,
    write_json,
)


def case():
    cache = WS / ".cache/ocs2"
    data = read(ROOT / "slots/W0-01/active.json")
    p = ROOT / "runs" / log()[5]["run"]
    need(
        (ROOT / "slots/W0-01/cleanup.error").read_text().endswith("ValueError: frozen area\n"),
        "specific issue",
    )
    info = read(p / "metrics.json")
    need(
        info["ready"] and info["status"] == "PASS" and not info["v1"]["interventions"],
        "no protection",
    )
    native.r3.qualified(p, "fixed")
    need(
        read(ROOT / "slots/W0-01/review/result.json")["unloaded_pass"]
        and read(ROOT / "slots/W0-01/api/truth.json")["status"] == "PASS",
        "preflight",
    )
    now = cache_check(data, p, cache)
    others = list(Path("../rua-sys0-r4/outputs/SYS0-R4").rglob("dynamics_flow_map_lib.so"))
    references = collect(prior())
    need(now == references and len(others) >= 2, "reference")
    tested = []
    for f in others:
        for v in f.parents[2].glob("*/cppad_generated/*.so"):
            target = next(val for name, val in now.items() if name.endswith("/" + v.name))
            buf = v.read_bytes()
            # A copy in memory with one altered executable byte must fail.
            fake = bytearray(buf)
            fake[0x1050] ^= 1
            need(identity(buf) == target and identity(fake) != target, "ELF mutation")
            tested.append(dict(name=v.name, raw=sha(v), checked=target))
    libs = {str(p.relative_to(WS)): sha(p) for p in cache.rglob("*.so")}
    frozen = read(PINS)
    need(
        libs.keys() == frozen["cache"].keys()
        and all(libs[k] != v for k, v in frozen["cache"].items()),
        "expected reproducer",
    )
    return dict(
        original=sha(PINS),
        cache=libs,
        output=now,
        examples=tested,
        original_result="TECH_ERROR",
        native_status="PASS",
        query="PASS",
        scope="one adapter change: separate per-launch auto-generated files from installed inputs",
    )


if __name__ == "__main__":
    with native.own(WS, native.r3.r2.OUT):
        s = check()
        need(
            s["allocated"] == ["W0-01"]
            and len(log()) == 7
            and log()[5]["status"] == "TECH_ERROR"
            and log()[5]["shared_stop"],
            "only cache reproducer",
        )
        data = case()
        pin = ROOT / "cache-review.json"
        frozen, _ = provider(reconcile=data)
        need(frozen["cache"] == data["cache"], "runtime")
        write_json(pin, data)
        record(
            "repair",
            [pin],
            issue="generated-artifact-accounting",
            resolves=5,
            preserves="W0-01 technical error",
            remaining=["W0-02", "W0-03", "W0-04"],
            next=cmd("W0-02"),
        )
        print("Counterexample verified", len(data["examples"]), "changed text refused")
