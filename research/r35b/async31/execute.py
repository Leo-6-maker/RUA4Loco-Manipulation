"""B3.1 only. Default preflight cannot claim a grant. No G3 or A imports."""

import re

from .. import matrix13
from ..b2.intake import INIT, load, require, same
from ..b3.verify import verify
from . import judge

FLAGS = ("physical_window_42", "credible_on_time_claim", "full_acceptance")
BUSY = "terminal_busy_count"
COSTS = (
    "arm_proposals",
    "busy_per_ARM_proposal",
    "withdrawals",
    "redecisions",
    "conflict_withdrawals",
    "effective_replacements",
    "drive",
    "inferred",
    "unresolved",
    "duplicates",
    "timeouts",
    "skipped_frames",
    "decision_skips",
    "base_path_m",
)


def preflight(ctx):
    proof = verify()
    plan = load(judge.MATRIX)
    cfg = ctx["config"]
    require(
        proof["cells"] == 24
        and proof["sha256"] == cfg["matrix_sha256"] == judge.MATRIX_SHA
        and same(ctx["cells"], plan["cells"])
        and same(cfg["fixed"], plan["common"])
        and same(cfg["assets"], plan["assets"])
        and same(cfg["cache"], load(judge.G2)["private_cache_before_launch"])
        and cfg["latest_arrival_limit_ms"] == 100
        and cfg["capture_limit_ms"] == 25
        and cfg["xr_revision"] == judge.xr.REVISION
        and cfg["xr_sha256"] == judge.xr.ARCHIVE
        and plan["primary"] == [*FLAGS, BUSY],
        "changed B3 inputs",
    )


def review_template(ctx, sha):
    require(
        isinstance(sha, str) and re.fullmatch("[a-f0-9]{40}", sha) and int(sha, 16), "execution SHA"
    )
    return dict(
        stage="B3",
        version="B3.1",
        plan_sha=matrix13.PLAN,
        b13=matrix13.BASE,
        shared_sha=ctx["config"]["shared_sha"],
        execution_sha=sha,
        config_sha256=ctx["config_sha256"],
        matrix_sha256=judge.MATRIX_SHA,
        cells=24,
        pairs=12,
        reruns=0,
        launch_allowed=False,
    )


def validate(ctx, external):
    review = ctx["review"]
    require(same(review, review_template(ctx, review["execution_sha"])), "B3 review mismatch")


def spec(ctx, cell):
    require(any(same(cell, c) for c in ctx["cells"]), "outside B3 matrix")
    return (
        dict(
            **cell,
            family="F1",
            seed=0,
            obs_mode="oracle",
            async_rt=True,
            sha=ctx["review"]["execution_sha"],
            config_sha256=ctx["config_sha256"],
            matrix_sha256=judge.MATRIX_SHA,
        ),
        [INIT],
        None,
    )


def check(root, cell, ctx, earlier):
    folder = root / cell["run_id"]
    row = judge.audit(folder, cell, ctx["review"])
    binding = load(folder / "binding.json")
    start = load(folder / "start.json")
    require(
        start["pid"] == binding["pid"]
        and start["pid"] > 0
        and start["run_id"] == cell["run_id"]
        and start["ns"] > 0,
        "start identity",
    )
    identities = {binding["session_id"], binding["transport_id"]}
    require(all(identities.isdisjoint(r["identities"]) for r in earlier), "reused session")
    row["identities"] = sorted(identities)
    return row


def _paired(pair, by_id):
    indexed = {c["scheduler"]: by_id.get(c["run_id"]) for c in pair}
    r0, r1 = indexed["R0"], indexed["R1"]
    first = pair[0]
    out = dict(
        pair_id=first["pair_id"],
        transport=first["transport"],
        delay_ms=first["delay_ms"],
        repeat=first["repeat"],
        first=first["scheduler"],
        runs=[c["run_id"] for c in pair],
        delta_R1_minus_R0=None,
        no_regression=None,
        triggered=None,
        paired_replacement=False,
    )
    if not (r0 and r1):
        return out
    delta = {
        k: None if r0[k] is None or r1[k] is None else r1[k] - r0[k] for k in (*FLAGS, BUSY, *COSTS)
    }
    known = all(delta[k] is not None for k in FLAGS)
    triggered = r0[BUSY] > 0
    out.update(
        delta_R1_minus_R0=delta,
        triggered=triggered,
        no_regression=(all(delta[k] >= 0 for k in FLAGS) and delta[BUSY] <= 0) if known else None,
        paired_replacement=bool(
            triggered
            and r0["validated"]
            and r1["validated"]
            and r1["conflict_withdrawals"]
            and r1["redecisions"]
            and r1["effective_replacements"]
            and r1["full_acceptance"]
        ),
    )
    return out


def summary(ctx, results):
    cells = ctx["cells"]
    require(
        same(cells, load(judge.MATRIX)["cells"])
        and len(results) <= 24
        and all(
            same({k: r[k] for k in c}, c)
            for r, c in zip(results, cells[: len(results)], strict=True)
        ),
        "allocation order",
    )
    by_id = {r["run_id"]: r for r in results}
    pairs = [_paired(cells[i : i + 2], by_id) for i in range(0, 24, 2)]
    groups = []
    for route in ("direct", "xr"):
        for delay in (0, 40):
            block = [p for p in pairs if (p["transport"], p["delay_ms"]) == (route, delay)]
            selected = [r for r in results if (r["transport"], r["delay_ms"]) == (route, delay)]
            r1 = [r for r in selected if r["scheduler"] == "R1"]
            evidence = sum(p["paired_replacement"] for p in block)
            triggered = sum(p["triggered"] is True for p in block)
            complete = len(selected) == 6
            target = (
                all(all(r[k] is True for k in FLAGS) and r[BUSY] == 0 for r in r1)
                if delay
                else all(p["no_regression"] is True for p in block)
            )
            red = any(r["red_lines"] for r in selected)
            state = (
                "incomplete"
                if not complete
                else "invalid"
                if red
                else "untriggered"
                if not triggered
                else "no_paired_replacement"
                if not evidence
                else "observed"
            )
            groups.append(
                dict(
                    transport=route,
                    delay_ms=delay,
                    allocated_pairs=3,
                    complete_pairs=sum(p["delta_R1_minus_R0"] is not None for p in block),
                    directions=block,
                    r0_busy_pairs=triggered,
                    paired_replacements=evidence,
                    mechanism=state,
                    target_met=complete and target and not red,
                    per_cell=[
                        {
                            k: r[k]
                            for k in (
                                "run_id",
                                "scheduler",
                                *FLAGS,
                                BUSY,
                                *COSTS,
                                "delay_distributions_by_clock",
                                "reason",
                                "status",
                                "validated",
                                "red_lines",
                            )
                        }
                        for r in selected
                    ],
                )
            )
    on_time = [r for r in results if r["scheduler"] == "R1" and r["delay_ms"] == 40]
    target = all(g["target_met"] for g in groups)
    return dict(
        allocated=24,
        missing=[c["run_id"] for c in cells if c["run_id"] not in by_id],
        failed_runs=[r["run_id"] for r in results if not r["full_acceptance"] or r["red_lines"]],
        strata=groups,
        r1_40=dict(
            allocated=6,
            observed=len(on_time),
            passes={k: sum(r[k] is True for r in on_time) for k in FLAGS},
            observed_busy=sum(r[BUSY] for r in on_time) if on_time else None,
        ),
        endpoints_met=target,
        mechanism_supported=target
        and all(g["mechanism"] == "observed" for g in groups if g["delay_ms"] == 40),
        unit="adjacent cold-start pair; same-seed scheduling jitter only",
    )


if __name__ == "__main__":
    raise SystemExit(matrix13.cli("B3", preflight, validate, spec, check, summary))
