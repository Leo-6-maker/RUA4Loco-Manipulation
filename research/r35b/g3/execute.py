"""G3. Default mode is CPU preflight. A review file alone cannot start a plant."""

from .. import matrix13
from ..b2 import audit, intake, parity
from ..b2.check import grouped
from ..b2.intake import load, require, same
from . import bridge, reference


def preflight(ctx):
    intake.preflight()
    bridge.mapping()
    require(
        ctx["config"]["selectors_sha256"] == bridge.SELECTOR_SHA
        and ctx["config"]["bundle_sha256"] == bridge.commitment(bridge.FILES)
        and ctx["config"]["segments"] == bridge.SEGMENTS
        and ctx["config"]["files"] == bridge.FILES
        and ctx["config"]["a_sha"] == bridge.A_SHA
        and ctx["config"]["fixed"] == intake.settings()
        and ctx["cells"] == intake.allocation()["cells"],
        "unregistered synchronous inputs",
    )


def validate(ctx, external):
    review = ctx["review"]
    require(review["b_sha"] == matrix13.BASE, "wrong B1.3")
    ctx["segments"] = bridge.validate(external / "bundle", review)
    # Only these four exact simulator lines are projected. The policy
    # factory receives MobileRequest, never the bundle or these inputs.
    ctx["f7"] = load(external / "bundle/inputs.json")["g3_online_tasks"][0]["simulator_only"][
        "disturbance_lines"
    ]


def spec(ctx, cell):
    require(any(same(cell, c) for c in ctx["cells"]), "outside sync matrix")
    review = ctx["review"]
    inputs = dict(
        **cell,
        sha=review["integration_sha"],
        fixed=intake.settings(),
        scheduler="R0",
        async_rt=False,
        delay_ms=0,
        review_sha256=audit.canonical(review),
        config_sha256=ctx["config_sha256"],
        matrix_sha256=bridge.MATRIX_SHA,
    )
    lines = ctx["f7"] if cell["family"] == "F7" else intake.SCRIPTS[cell["family"]]
    require(same(lines, intake.SCRIPTS[cell["family"]]), "script mismatch")
    return inputs, lines, reference if cell["transport"] == "reference" else None


def check(root, cell, ctx, earlier):
    """Keep pair fidelity even if the physical endpoint is missing or refused."""
    name = cell["run_id"]
    folder = root / name
    out = dict(**cell, accepted=False, red_lines=[], pairs=[], segments={})
    try:
        result = audit.audit(folder, cell, ctx["review"], ctx["segments"])
        data = load(folder / "result.json")
        inputs = load(folder / "inputs.json")
        require(
            inputs["config_sha256"] == ctx["config_sha256"]
            and inputs["assets"] == ctx["config"]["assets"]
            and inputs["cache"] == ctx["config"]["cache"]
            and inputs["async_rt"] is False
            and inputs["delay_ms"] == 0,
            "runtime configuration",
        )
        require(
            load(folder / "hashes.json").get("start.json") == intake.digest(folder / "start.json"),
            "unsealed start witness",
        )
        if cell["family"] == "F7":
            require(data["score"]["hold_feet"] is True, "F7 short HOLD feet")
        start = load(folder / "start.json")
        with (folder / "feed.bin").open("rb") as fp:
            packet = parity.BINARY["feed.bin"]
            first = packet.unpack(fp.read(packet.size))
        require(
            start["run_id"] == name and start["pid"] > 0 and start["ns"] <= first[-1],
            "start witness",
        )
        if cell["transport"] == "reference":
            reference.verify(folder, data)
        else:
            require(
                load(folder / "binding.json")["pid"] == load(folder / "start.json")["pid"],
                "foreign child",
            )
        require(all(v.get("session") != result["session"] for v in earlier), "duplicate session")
        require(result["seal"] == intake.digest(folder / "hashes.json"), "changed seal")
        out.update(result)
        if not result["accepted"]:
            out["red_lines"].append("assignment not established")
    except Exception as exc:
        out["red_lines"].append("audit " + str(exc)[:200])
    if cell["family"] == "F7":
        try:
            slices = parity.segment_hashes(folder)
            out["segments"] = {
                k: dict(actual=slices[k], expected=h, equal=slices[k] == h)
                for k, h in ctx["segments"].items()
            }
            require(
                all(v["equal"] for v in out["segments"].values()), "F7 cross-version difference"
            )
        except Exception as exc:
            out["red_lines"].append("segments " + str(exc)[:200])
    for prior in earlier:
        if prior["family"] != cell["family"]:
            continue
        left = prior["run_id"]
        try:
            detail = parity.compare(root / left, folder)
        except Exception as exc:
            detail = dict(equal=False, failure=str(exc)[:200])
        out["pairs"].append(dict(left=left, right=name, **detail))
        if not detail["equal"]:
            out["red_lines"].append(f"first unexplained difference {left}/{name}")
    return out


def summary(ctx, results):
    rows = {r["run_id"]: r for r in results}
    matrix = intake.allocation()
    require(
        [r["run_id"] for r in results] == [c["run_id"] for c in matrix["cells"][: len(results)]],
        "order",
    )
    comparisons = [p for r in results for p in r["pairs"]]
    actual = {(p["left"], p["right"]): p for p in comparisons}
    required = [tuple(p) for p in matrix["pairs"]]
    require(len(actual) == len(comparisons) and set(actual) <= set(required), "unregistered pair")
    failures = [list(pair) for pair, p in actual.items() if not p["equal"]]
    missing = [list(pair) for pair in required if pair not in actual]
    streams = [s for pair in comparisons for s in pair.get("streams", {}).values()]
    equivalence = (
        not failures
        and not missing
        and len(streams) == 84
        and all(set(p["streams"]) == set(parity.BINARY) | set(parity.HEADER) for p in comparisons)
        and all(
            s["equal"] and s["normalized_sha256"][0] == s["normalized_sha256"][1] for s in streams
        )
    )
    accepted = len(rows) == 12 and all(r["accepted"] for r in results)
    return dict(
        counts=grouped(ctx["cells"], rows),
        missing_runs=[c["run_id"] for c in matrix["cells"] if c["run_id"] not in rows],
        failed_runs=[r["run_id"] for r in results if not r["accepted"] or r["red_lines"]],
        pairs=len(comparisons),
        failed_pairs=failures,
        missing_pairs=missing,
        stream_count=len(streams),
        matching_raw=sum(s["raw_sha256"][0] == s["raw_sha256"][1] for s in streams),
        matching_normalized=sum(s["equal"] for s in streams),
        masked=matrix["masked"],
        slices=matrix["reference_slices"],
        fidelity=equivalence,
        task_acceptance=accepted,
        passed=equivalence and accepted and not any(r["red_lines"] for r in results),
    )


if __name__ == "__main__":
    raise SystemExit(matrix13.cli("G3", preflight, validate, spec, check, summary))
