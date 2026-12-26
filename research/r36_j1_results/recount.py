"""Public recount for the stopped J1 batch. Python 3.11+, standard library only.

This verifies the reduced data, not private bytes or live run authority. It
has no simulation or consumption path. Run from the root of the result tree.
"""

from __future__ import annotations

import math
from collections import Counter
from pathlib import Path

from .audit_io import (
    ARMS,
    BINDING,
    EVIDENCE,
    EXEC,
    LOCK,
    MAIN,
    META,
    PILOT,
    ROOT,
    check,
    csv_value,
    design,
    digest,
    encode,
    parse,
    read,
    read_csv,
)
from .clocks import sensitivity
from .contact_map import chart, confusion
from .headroom import probe
from .summary import summarize

RESULT = ROOT / "reports/r36_joint/results"
BATCH = "50d28865b8b9d7a49d84d2edb9e30b01ef2695ef7166002128fe2ca35c442182"


def hashes(base, manifest):
    paths = set()
    for line in manifest.read_text(encoding="utf-8").splitlines():
        h, name = line.split("  ", 1)
        check(
            name not in paths
            and not Path(name).is_absolute()
            and (base / name).resolve().is_relative_to(base.resolve())
            and ".." not in Path(name).parts
            and digest(base / name) == h,
            "manifest: " + name,
        )
        paths.add(name)
    check(paths, "empty checksum file")
    return paths


def close(a, b):
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(close(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(close(v, b[k]) for k, v in a.items())
    return a == b


def same_table(file, entries):
    items = read_csv(file)
    check(len(items) == len(entries) and len(items) > 0, "table length")
    keys = {k for r in entries for k in r}
    check(set(items[0]) == keys, "column drift")
    for m, x in zip(items, entries, strict=True):
        for k, y in m.items():
            value = csv_value(x.get(k))
            check(
                close(float(y), value) if isinstance(value, float) else y == str(value),
                f"{file.name} field {k}",
            )


def check_rows(base, rows):
    for a, x in zip(design(base), rows, strict=True):
        check(
            encode([a[k] for k in META]) == encode([x[k] for k in META]),
            "reordered or mismatched cell",
        )
        i = x["order"]
        check(x["started"] is (i <= 22) and x["completed"] is (i <= 21), "wrong prefix")
        if i <= 21:
            check(
                x["full_window"] is True
                and x["safe"] is True
                and x["physical_window_42"] is x["at42"] is True
                and x["credible_claim"] is True
                and x["caller_received"] is True
                and (x["full_acceptance"] is x["ack_verified"] is (i not in (6, 7, 8))),
                "inconsistent physical or execution outcome",
            )
        else:
            check(
                all(
                    x.get(k) is None
                    for k in (
                        "caller_received",
                        "full_acceptance",
                        "credible_claim",
                        "false_public",
                        "unauthorized",
                        "physical_window_42",
                    )
                ),
                "unknown converted to result",
            )
            if i == 22:
                check(
                    x["at42"] is False
                    and x["collision"] is True
                    and x["violation"] is True
                    and x["safety_stop"] is True
                    and x["observed"] == 18883
                    and not x["proceed_after_review"],
                    "missing safety stop",
                )
            else:
                check(
                    x["status"] == "not_started_after_stop" and x["at42"] is None,
                    "scored unrun cell",
                )


def recompute_alerts(path):
    """Replay the reduced gate inputs, withholding outcome and receiver fields."""
    from itertools import groupby

    data = read_csv(path)
    keys = (
        "order",
        "block_id",
        "arm",
        "phase",
        "cid",
        "propose",
        "check",
        "epoch",
        "prior_id",
        "prior_seen_tick",
        "propose_tcp_mm",
        "check_tcp_mm",
        "dz_mm",
    )
    rows = []
    for _, group in groupby(data, key=lambda v: (v["block_id"], v["order"])):
        rows.extend(probe([{k: x[k] for k in keys} for x in group]))
    for signals, saved in zip(rows, data, strict=True):
        for k, v in signals.items():
            z = csv_value(v)
            check(
                close(float(saved[k]), z) if isinstance(z, float) else saved[k] == str(z),
                "alert prefix mismatch",
            )
    return rows


def verify(directory=RESULT, base=ROOT):
    folder = directory / "evidence"
    sums = hashes(directory, directory / "SHA256SUMS")
    sources = hashes(base, directory / "SOURCES.sha256")
    expected = {str(f.relative_to(directory).as_posix()) for f in folder.rglob("*") if f.is_file()}
    check(
        expected <= sums
        and {"SOURCES.sha256", "REPORT.md", "index.html", "MEASURES.md", "REPRODUCE.md"} <= sums,
        "missing report digests",
    )
    trace = read(folder / "provenance.json")
    check(
        trace["versions"]["E"] == EXEC
        and trace["versions"]["Q"] == EVIDENCE
        and trace["versions"]["M"] == MAIN
        and trace["pilot_sha256"] == PILOT
        and trace["execution_lock_sha256"] == LOCK
        and trace["binding_sha256"] == BINDING
        and trace["batch_sha256"] == BATCH,
        "binding drift",
    )
    index = read_csv(folder / "raw_index.csv")
    raw = {r["path"]: r["sha256"] for r in index}
    check(
        len(raw) == len(index) == trace["raw_files"]
        and sum(int(i["size"]) for i in index) == trace["raw_bytes"]
        and raw["batch-seal.json"] == BATCH,
        "local index mismatch",
    )
    rows = read(folder / "ledger.json")
    check_rows(base, rows)
    same_table(folder / "ledger.csv", rows)
    summary, pairs, strata = summarize(rows)
    check(close(parse(encode(summary)), read(folder / "summary.json")), "statistical drift")
    same_table(folder / "paired.csv", pairs)
    same_table(folder / "sensitivity.csv", strata)
    records = read(folder / "independent.json")
    for x, y in zip(rows, records["cells"], strict=True):
        check(
            all(
                x[k] == y[k]
                for k in (
                    "order",
                    "arm",
                    "block_id",
                    "started",
                    "at42",
                    "credible_claim",
                    "full_acceptance",
                )
            ),
            "reviewer mismatch",
        )
        if x["started"]:
            n = x["order"]
            check(
                raw[f"checked-{n:03}.json"] == x["checked_sha256"]
                and raw[x["run_id"] + "/physical.json"] == x["physical_sha256"]
                and raw[x["run_id"] + "/grade.json"] == x["grade_sha256"],
                "raw audit trail",
            )
    commands = read_csv(folder / "commands.csv")
    cmdcount = Counter((int(c["order"]), c["state"]) for c in commands)
    for x in rows:
        n = x["order"]
        expected_sent = x.get("sent", 0)
        check(
            cmdcount[n, "sent"] == expected_sent
            and cmdcount[n, "withdrawn"] == x.get("withdrawn", 0),
            "command totals",
        )
    check(
        len(commands) == sum(x.get("policy_commands", 0) for x in rows)
        and len(commands) == len({(z["order"], z["cid"]) for z in commands}),
        "command ID collision",
    )
    for q in commands:
        check(
            (
                q["state"] == "withdrawn"
                and q["rx"] == q["sent_tick"] == "NA"
                and q["accepted"] == "0"
            )
            or (
                q["state"] == "sent"
                and q["rx"] != "NA"
                and q["reason"] == "allow"
                and int(q["rx_tick"]) < 4200
                and ((q["accepted"] == "0") == (q["rx"] == "busy"))
            ),
            "dispatch mismatch",
        )
    views = read_csv(folder / "clock_sources.csv")
    sel = read_csv(folder / "selector.csv")
    check(
        len(views) == 100 and len({y["choice_sha256"] for y in views}) == len(views),
        "unbound choices",
    )
    for y, z in zip(views, sel, strict=True):
        check(
            all(z[k] == y[k] for k in z.keys() & y.keys())
            and int(y["source_age"]) == int(y["repeat_age"]) + 3
            and (y["option_gate"] == "open") == (z["fallback"] == "0"),
            "inconsistent age or fallback",
        )
    same_table(folder / "age_sensitivity.csv", sensitivity(views))
    episodes = read_csv(folder / "placements.csv")
    check(
        len(episodes) == 39
        and all(
            math.isclose(
                float(x["retract_from_mm"])
                + float(x["retract_delta_mm"])
                - float(x["tcp_rx_z_mm"]),
                float(x["up_target_margin_mm"]),
                abs_tol=1e-8,
            )
            for x in episodes
        ),
        "anchor arithmetic",
    )
    check(
        [(x["order"], x["attempt"]) for x in episodes if float(x["up_target_margin_mm"]) < 0]
        == [("22", "2")],
        "unexpected lower target",
    )
    prefixes = recompute_alerts(folder / "descent_checks.csv")
    first_rises = read_csv(folder / "rise_checks.csv")
    prior = recompute_alerts(folder / "history_checks.csv")
    check(len(first_rises) == 78 and len(prior) == 565 and len(prefixes) == 410, "action counts")
    packet = {(x["order"], x["cid"]): x for x in commands}
    for q in prefixes:
        c = packet[q["order"], q["cid"]]
        check(
            all(
                q[k] == c[k]
                for k in ("phase", "propose", "check", "epoch", "prior_seen_tick", "prior_id")
            )
            and (q["stage"] == "hand" or close(float(q["dz_mm"]), parse(c["payload"])[2] * 1000)),
            "packet binding",
        )
    rises = {(x["order"], x["cid"]): x for x in prefixes if x["stage"] == "up"}
    for v in first_rises:
        z = rises[v["order"], v["cid"]]
        check(
            close(float(v["proxy_mm"]), z["headroom_actual_packet_mm"])
            and close(float(v["end_mm"]) - float(v["start_z_mm"]), float(v["target_margin_mm"])),
            "reversal arithmetic",
        )
    same_table(folder / "support_counts.csv", confusion(read_csv(folder / "support_proxy.csv")))
    svg = chart(folder)
    check(
        svg == (directory / "support.svg").read_text(encoding="utf-8")
        and svg in (directory / "index.html").read_text(encoding="utf-8"),
        "support map mismatch",
    )
    historical = read_csv(folder / "history_retraction.csv")
    check(
        len(read_csv(folder / "history_sources.csv")) == 452
        and len(historical) == 474
        and sum(int(x["up_ends_lower"]) for x in historical) == 52
        and sum(int(x["table_alarm_before_next"]) for x in historical) == 1,
        "earlier controls",
    )
    return summary, len(sums), len(sources)


if __name__ == "__main__":
    totals, nfiles, ncode = verify()
    print(f"J1  {nfiles} evidence files / {ncode} source and input files verified")
    print("arm   started   delivered   failed   unknown   verified   receipts")
    for arm in ARMS:
        m = totals["arms"][arm]["metrics"]
        v = m["at42"]
        print(
            f"{arm:3s} {m['started']['yes']:8d} {v['yes']:11d} {v['no']:8d} {v['missing']:9d} {m['full_acceptance']['yes']:10d} {m['caller_received']['yes']:10d}"
        )
    for name, value in totals["statistics"]["at42"].items():
        pairs = value["complete"]
        print(
            name,
            "known W/T/L",
            pairs["wins"],
            pairs["ties"],
            pairs["losses"],
            "bounds",
            value["bounds"],
        )
    print("STOPPED / 22 sealed / 138 not started / reduced data only")
