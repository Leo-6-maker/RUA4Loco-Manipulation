"""Portable, offline sanity checks of the reduced G0 records."""

import math
from collections import Counter
from statistics import median

from .records import J1, REPORT, check, data, rows, sha


def verify(root=REPORT / "g0"):
    ids = data(root / "identities.json")
    check(ids["original"]["index"] == sha(J1 / "raw_index.csv"), "raw link")
    footprint = rows(J1 / "raw_index.csv")
    check(
        len(footprint) == ids["original"]["files"] == 1362
        and sum(int(z["size"]) for z in footprint) == ids["original"]["bytes"],
        "raw inventory",
    )
    ledger = rows(J1 / "ledger.csv")
    signatures = {m["path"]: m["sha256"] for m in footprint}
    for a, b in zip(ids["frozen"], ledger[:22], strict=True):
        check(
            a["order"] == int(b["order"])
            and a["arm"] == b["arm"]
            and a["proposals"] == int(b["decisions"]),
            "schedule",
        )
        for k, f in [("inputs", "feed.bin"), ("record", "record.json"), ("receiver", "events.csv")]:
            check(a[k] == signatures[b["run_id"] + "/" + f], "prior input")
    check(
        len(ledger) == 160
        and sum(a["at42"] == "1" for a in ledger) == 21
        and sum(a["started"] == "1" for a in ledger) == 22
        and Counter(a["full_acceptance"] for a in ledger[:22]) == {"1": 18, "0": 3, "NA": 1},
        "physical and settlement denominators",
    )
    lost = rows(root / "transactions.csv")
    down = rows(root / "descents.csv")
    places = rows(root / "placements.csv")
    by_id = {(m["order"], m["cid"]): m for m in rows(J1 / "commands.csv")}
    check(
        len(places) == 39
        and len(down) == 119
        and Counter(a["rx"] for a in lost) == {"busy": 10, "withdrawn": 9},
        "original scenes",
    )
    check(
        {(a["order"], a["cid"]) for a in down + lost}
        == {
            k
            for k, v in by_id.items()
            if v["rx"] == "busy" or v["state"] == "withdrawn" or v["phase"] == "DESCEND_PLACE"
        },
        "record coverage",
    )
    for z in down + lost:
        c = by_id[z["order"], z["cid"]]
        check(
            all(
                z[k] == c[j]
                for k, j in [
                    ("proposal", "propose"),
                    ("check", "check"),
                    ("rx_tick", "rx_tick"),
                    ("phase", "phase"),
                ]
            ),
            "clocks",
        )
        check(z["rx"] == ("withdrawn" if c["state"] == "withdrawn" else c["rx"]), "disposition")
    for p in places:
        entries = [z for z in down if z["attempt"] == p["attempt"] and z["order"] == p["order"]]
        check(len(entries) == int(p["n"]), "placement")
        for k, j in [("dz_mm", "down_requested_mm"), ("observed_down_mm", "down_actual_mm")]:
            actual = math.fsum(float(m[k]) for m in entries)
            check(abs((-actual if k == "dz_mm" else actual) - float(p[j])) < 1e-8, "units")
        check(
            abs(float(p["actual_margin_mm"]) - float(p["endpoint_mm"]) + float(p["tcp_at_rx_mm"]))
            < 1e-8,
            "margin",
        )
    incident = [z for z in down if z["order"] == "22" and z["attempt"] == "2"][2:]
    check([int(z["cid"]) for z in incident] == list(range(1103, 1109)), "sequence")
    print("G0: 22 historical prefixes, 39 placements, 119 effective descents, 10 busy, 9 vetoes")
    print(
        "1103-08: requested {:.3f} mm, observed {:.3f} mm through open".format(
            -sum(float(m["dz_mm"]) for m in incident),
            sum(float(m["observed_down_mm"]) for m in incident),
        )
    )
    print(
        "proposal vs bind bias medians (mm)",
        *[
            round(median(float(q[k]) for q in down if q["index"] == "1"), 3)
            for k in ("error_mm", "start_gap_mm")
        ],
    )


if __name__ == "__main__":
    verify()
