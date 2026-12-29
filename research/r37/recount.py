"""Audit the small public result tables without Python packages, XR, ROS, or a simulator."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from scripts.check_r37_plan import verify

from . import stats, witness
from .records import REPORT, check, digest, rows, sha

MARKERS = set(stats.SIGNS) | {
    "assigned",
    "dispatched",
    "physical_window_42",
    "safe",
    "last_chain",
    "retract_phase_exit",
    "tail_clear",
    "claim_window",
    "credible_claim",
    "signed_success",
}
INTEGERS = {
    "order",
    "position",
    "phase",
    "shift",
    "delay_ms",
    "vision_seed",
    "primary_credit",
    "claim_tick",
    "grasp_ms",
    "lift_ms",
    "last_open_ms",
    "exit_confirmed_ms",
    "closes",
    "opens",
    "releases",
    "recontacts",
    "observed",
    "bad_support",
    "bad_pad",
    "bad_position",
    "bad_speed",
    "bad_chain",
}


def parse(key, text):
    if text == "NA":
        return None
    if key in MARKERS:
        check(text in ("0", "1"), "invalid flag " + key)
        return text == "1"
    if key in INTEGERS:
        return int(text)
    if key in stats.COSTS:
        check(math.isfinite(float(text)) and float(text) >= 0, "impossible cost")
        return float(text)
    return text


def read_ledger(path):
    return [{k: parse(k, v) for k, v in row.items()} for row in rows(path / "ledger.csv")]


def limits(n, positive, negative):
    """Independent marginal by enumerating counts, not outcome vectors."""
    out = Counter()
    for w in range(n + 1):
        for loss in range(n + 1 - w):
            rest = n - w - loss
            multiplicity = math.comb(n, w) * math.comb(n - w, loss)
            out[w - loss] += (
                multiplicity * positive**w * negative**loss * (n - positive - negative) ** rest
            )
    check(sum(out.values()) == n**n, "bad marginal")
    return [
        next(
            100 * k / n
            for k in sorted(out)
            if 40 * sum(v for z, v in out.items() if z <= k) >= q * n**n
        )
        for q in (1, 39)
    ]


def pairs_check(path, ledger):
    table = rows(path / "paired.csv")
    gr = stats.blocked(ledger)
    check(len(table) == len(gr) * 3 * len(stats.ENDPOINTS), "paired denominator")
    totals = defaultdict(list)
    for expected, r in zip(stats.paired(gr), table, strict=True):
        for k, v in expected.items():
            check(
                r[k] == ("NA" if v is None else str(int(v)) if isinstance(v, bool) else str(v)),
                "pair drift " + k,
            )
        totals[(r["endpoint"], r["comparison"])].append((expected["trial"], expected["reference"]))
    contrasts = rows(path / "contrasts.csv")
    for item, r in zip(stats.strata(gr), contrasts, strict=True):
        check(
            all(r[k] == ("NA" if v is None else str(v)) for k, v in item.items()),
            "changed contrast",
        )
        if r["subset"] != "all":
            continue
        outcomes = totals[r["endpoint"], r["comparison"]]
        n = len(gr)
        check(len(outcomes) == n, "repeated pair")
        gap = [int(a is True) - int(b is True) for a, b in outcomes]
        w = sum(a is True and b is False for a, b in outcomes)
        loss = sum(a is False and b is True for a, b in outcomes)
        check(
            w == int(r["win"])
            and loss == int(r["loss"])
            and 100 * sum(gap) / n == float(r["net_pp"])
            and 100 * sum(int(a is True) - int(b is not False) for a, b in outcomes) / n
            == float(r["min_pp"])
            and 100 * sum(int(a is not False) - int(b is True) for a, b in outcomes) / n
            == float(r["max_pp"])
            and limits(n, gap.count(1), gap.count(-1))
            == [float(r[k]) for k in ("boot_low_pp", "boot_high_pp")],
            "independent count or interval drift",
        )
        if w + loss:
            p = sum(
                math.comb(w + loss, i)
                for i in range(w + loss + 1)
                if abs(2 * i - w - loss) >= abs(w - loss)
            ) / (2 ** (w + loss))
            check(p == float(r["exact_p"]), "discordant tail")
        else:
            check(r["exact_p"] == "NA", "no informative discordance")
    summary = stats.summary(gr)
    check(summary == json.loads((path / "summary.json").read_bytes()), "arm totals")
    return summary, [r for r in contrasts if r["subset"] == "all" and r["endpoint"] == "at42"]


def check_assignment(path, stage, table, config):
    spec = next(p for p in config["phases"] if p["stage"] == stage)
    ledger = read_ledger(path)
    assigned = rows(path / "assignments.csv")
    check(len(assigned) == len(ledger) == len(table) * 4, "allocation size")
    for i, (a, r) in enumerate(zip(assigned, ledger, strict=True)):
        q = table[i // 4]
        pos = i % 4 + 1
        expected = digest([config["campaign"], stage, spec["sha256"], i + 1])[:24]
        check(
            a["run_id"] == r["run_id"] == expected
            and r["order"] == i + 1
            and a["order"] == str(i + 1)
            and a["arm"] == r["arm"] == q[f"arm_{pos}"]
            and r["position"] == pos
            and all(
                a[k] == str(r[k]) == q[k]
                for k in ("block_id", "phase", "shift", "template", "vision_seed")
            )
            and a["stage"] == r["stage"] == stage
            and a["policy"] == r["policy"] == "H1"
            and r["scheduler"] == "R1"
            and int(a["origin_step"]) == (2300 + int(q["shift"])) * 5 // 2
            and r["delay_ms"] == int(q["xr_added_ms"])
            and a["duration_ticks"] == "4200"
            and a["skills"] == "G1"
            and a["transport"] == "xr"
            and r["assigned"]
            and r["primary_credit"] == int(r["at42"] is True),
            "wrong cell or primary credit",
        )
    return ledger


def check_physical(path, ledger):
    packs = [json.loads(line) for line in (path / "physical.jsonl").read_bytes().splitlines()]
    check(
        [x["order"] for x in packs] == [r["order"] for r in ledger if r.get("evidence")],
        "unaccounted physical packet",
    )
    for item in packs:
        r = ledger[item["order"] - 1]
        p = item["proof"]
        check(
            r["started"] and r["evidence"] == digest(p) and r["observed"] == p["n"],
            "physical packet",
        )
        readout, _ = witness.compute(p, r["template"], r["claim_tick"])
        for k, v in readout.items():
            check(v == r[k], f"{r['order']} {k}: {v} != {r[k]}")
        check(
            (r["at42"] is True and r["measured_exit42"] is True) == (r["delivered_exit42"] is True),
            "incorrect exit intersection",
        )
        if r["full_acceptance"]:
            check(
                r["at42"]
                and r["credible_claim"]
                and r["caller_received"]
                and r["chain_clean"]
                and not r["false_public"],
                "false acceptance",
            )
    return len(packs)


def recount(path, stage, config, table):
    meta = json.loads((path / "stage.json").read_bytes())
    check(
        meta["stage"] == stage
        and sha(path / "ledger.csv") == meta["ledger"]
        and sha(path / "raw_index.csv") == meta["raw_index"]
        and sha(path / "physical.jsonl") == meta["physical"],
        "wrong file set",
    )
    ledger = check_assignment(path, stage, table, config)
    checked = check_physical(path, ledger)
    check(
        sum(r["started"] for r in ledger) == meta["started"]
        and sum(r["finished"] for r in ledger) == meta["closed"]
        and len(ledger) == meta["assigned"],
        "stage totals",
    )
    check(all(r["started"] == (r["order"] <= meta["started"]) for r in ledger), "not a prefix")
    if meta["complete"]:
        check(meta["started"] == checked == len(ledger) == meta["closed"], "missing experiment")
    summary, comparisons = pairs_check(path, ledger)
    print(stage, "assigned", len(ledger), "started", meta["started"], "interval checks", checked)
    for name, row in summary.items():
        m = row["measures"]
        print(
            name,
            "N",
            row["n"],
            "at42",
            m["at42"]["yes"],
            "unknown",
            m["at42"]["unknown"],
            "delivery+exit",
            m["delivered_exit42"]["yes"],
            "credible",
            m["credible_claim"]["yes"],
            "acceptance",
            m["full_acceptance"]["yes"],
        )
    for r in comparisons:
        print(
            r["comparison"],
            "W/T+/T-/L/?",
            "/".join(r[k] for k in ("win", "both_yes", "both_no", "loss", "unknown")),
            "net pp",
            r["net_pp"],
            "truth bounds",
            r["min_pp"],
            r["max_pp"],
            "bootstrap95",
            r["boot_low_pp"],
            r["boot_high_pp"],
            "p",
            r["exact_p"],
        )
    return ledger


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPORT)
    parser.add_argument("--stage", choices=["D", "V"])
    args = parser.parse_args()
    configuration, tables = verify()
    for name in [args.stage] if args.stage else ("D", "V"):
        recount(args.root / name, name, configuration, tables[name])
