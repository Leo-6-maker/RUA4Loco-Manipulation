"""Portable audit of the committed projection. Standard library only; never reads the simulator."""

import csv
import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[3]
REPORT = ROOT / "reports/r35b/b43"
DESIGN = "f9863b5e9f3e2fa6696604606be54efaa079392660401c3e61e1fd45432047a9"


def need(cond, why):
    if not cond:
        raise ValueError(why)


def tables(name):
    with (REPORT / name).open(newline="") as f:
        return list(csv.DictReader(f))


def verify(row, design, commands, e):
    need(
        row["run_id"] == f"b4_{design['order']:02}"
        and all(str(v) == row[k] for k, v in design.items()),
        "allocation",
    )
    if row["status"] == "not_checked":
        need(not commands, "orphan commands")
        return
    need(len(commands) == len({x["request_id"] for x in commands}), "ID reuse")
    for x in commands:
        need(
            x["evidence_id"] == row["evidence_sha256"] and x["tick"] <= x["gate_tick"],
            "foreign evidence",
        )
        if x["state"] == "withdrawn":
            need(x["rx_tick"] is None and x["drive_step"] is None, "phantom receipt")
        if x["rx_tick"] is not None:
            need(
                x["rx_tick"] >= x["gate_tick"] and x["sim_step"] == 5750 + 5 * x["rx_tick"], "clock"
            )
    sequence = [c for c in commands if c["phase"] == "DESCEND_GRASP" and c["op"] == 1]
    n = design["arm_ordinal"]
    if len(sequence) >= n:
        c = sequence[n - 1]
        need(
            int(row["cid"]) == c["request_id"] and int(row["proposal"]) == c["tick"],
            "target ordinal",
        )
        if c["rx_tick"] is not None:
            diff = c["rx_tick"] - c["tick"]
            need(
                int(row["actual"]) == diff
                and row["status"]
                == ("achieved" if diff == design["rx_target_minus_proposal_ticks"] else "deviated"),
                "phase",
            )
            need(
                int(row["send_ns"]) <= int(row["rx_ns"]) and int(row["rx"]) == c["rx_tick"],
                "reception",
            )
        else:
            need(not row["actual"] and not row["rx"], "invented target receipt")
    else:
        need(row["status"] in {"absent", "insufficient"}, "missing target")
    if not row.get("red_lines"):
        need(
            sum(x["level"] == "drive" for x in sequence) == int(row["drives"]), "effective descents"
        )
        need(sum(x["event"] == "busy" for x in commands) == int(row["busy"]), "refusals")
        need(
            sum(x["state"] == "withdrawn" for x in commands) == int(row["withdrawals"]),
            "withdrawals",
        )
        contact = e["contact"]
        if contact["dual_step"] is None:
            need(not row["dual_error_mm"], "missing contact measured")
        else:
            sample = next(x for x in contact["samples"] if x["event"] == "first_dual")
            mm = math.dist(sample["tcp_mm"], contact["goal_mm"])
            need(
                sample["pad"] == 3
                and sample["step"] == int(row["dual_step"])
                and abs(mm - float(row["dual_error_mm"])) < 1e-7
                and str(mm > 6) == row["over_6mm"],
                "dual error",
            )
        need(row["at42"] == str(contact["at42"]["passed"]), "end window")
        if row["claim_tick"]:
            need((4200 - int(row["claim_tick"])) * 10 == int(row["slack_ms"]), "slack")
        if row["full"] == "True":
            need(
                row["terminal"] == "verified"
                and row["at42"] == row["claim_window"] == row["verified_claim42"] == "True"
                and not any(int(row[k]) for k in ("busy", "late", "unresolved")),
                "false acceptance",
            )


def run():
    design = (ROOT / "research/r35b/b4/B4_CONTACT_DESIGN.json").read_bytes()
    need(hashlib.sha256(design).hexdigest() == DESIGN, "design")
    manifest = json.loads((REPORT / "manifest.json").read_bytes())
    grant = manifest["grant"]
    need(
        hashlib.sha256(
            json.dumps(grant, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        == "efc67d85bbc47cfc37d7f1eb18207119d9d802636987be2cf5f10bb231bdca76",
        "approval",
    )
    rows = tables("episodes.csv")
    events = [json.loads(s) for s in (REPORT / "events.jsonl").read_text().splitlines()]
    observations = {x["run_id"]: x for x in json.loads((REPORT / "observations.json").read_bytes())}
    for row, d in zip(rows, json.loads(design)["cells"], strict=True):
        name = row["run_id"]
        verify(row, d, [x for x in events if x["run_id"] == name], observations.get(name))
    by_name = {x["run_id"]: x for x in rows}
    pairs = tables("pairs.csv")
    need(Counter(p["axis"] for p in pairs) == {"scheduler": 6, "phase": 12}, "comparisons")
    for p in pairs:
        x, y = by_name[p["left"]], by_name[p["right"]]
        if p.get("delta_dual_error_mm"):
            need(
                abs(
                    float(p["delta_dual_error_mm"])
                    - (float(y["dual_error_mm"]) - float(x["dual_error_mm"]))
                )
                < 1e-10,
                "paired endpoint",
            )
        if p["same_state"] == "True":
            need(
                p["attainment"] == "both_hit"
                and p["prefix"] == "matched"
                and not p["different_streams"],
                "causal overclaim",
            )
    print(
        "allocated",
        len(rows),
        "commands",
        len(events),
        "observed",
        dict(Counter(x["status"] for x in rows)),
    )
    for scheduler in ("R0", "R1"):
        a = [x for x in rows if x["scheduler"] == scheduler]
        values = [float(x["dual_error_mm"]) for x in a if x.get("dual_error_mm")]
        print(
            scheduler,
            len(a),
            {
                k: sum(x.get(k) == "True" for x in a)
                for k in ("at42", "verified_claim42", "full", "over_6mm")
            },
            "mean mm",
            mean(values) if values else None,
        )
    print("joint prefix evidence", Counter((p["axis"], p["prefix"]) for p in pairs))


if __name__ == "__main__":
    run()
