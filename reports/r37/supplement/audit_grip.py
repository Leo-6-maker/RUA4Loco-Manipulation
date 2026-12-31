"""Independent portable checks of the S1 reductions (Python standard library)."""

import math
from collections import Counter, defaultdict

from research.r37.records import REPORT, check, data, digest, rows

TOP = REPORT / "supplement/grip"


def audit(root=TOP):
    stop = data(root / "V17_stop.json")
    cmds = rows(root / "V17_commands.csv")
    check(len(cmds) == 10 and [int(v["cid"]) for v in cmds] == list(range(1001, 1011)), "prefix")
    check(
        stop["last_state"] + 1 == stop["alarm_step"] == 8885
        and stop["alarm_relative_ms"] == 6130
        and stop["last_state_relative_ms"] == 6128
        and stop["active_arm"] == 1009
        and stop["jaw_cmd"] == 1010,
        "boundary",
    )
    check(
        stop["native_exit"] == 2
        and not stop["table_flag_count"]
        and stop["collision_id"] is None
        and stop["delivery"] is False
        and stop["claim"] is None
        and stop["caller"]
        and stop["post_alarm_writes"] == 0
        and stop["status"] == "safety",
        "stop",
    )
    for r in cmds:
        check(
            int(r["propose_tick"]) <= int(r["write_tick"]) <= int(r["rx_tick"]) < 613
            and 5 * int(r["rx_tick"]) + stop["origin"] == int(r["rx_step"])
            and int(r["decision_w_ns"])
            <= int(r["gate_w_ns"])
            <= int(r["send_w_ns"])
            <= int(r["end_w_ns"])
            < stop["alarm_w_ns"]
            and int(r["send_w_ns"]) <= int(r["receive_w_ns"]) < stop["alarm_w_ns"]
            and r["accepted"] == "1",
            "time",
        )
        jaw = r["cid"] in ("1001", "1010")
        check(
            r["proxy_step" if jaw else "drive_step"] == r["rx_step"]
            and r["drive_step" if jaw else "proxy_step"] == "NA"
            and float(r["activation_residual"]) < 1e-8
            and r["epoch"] == "1",
            "effect",
        )
    check(not [c for c in rows(REPORT / "V/commands.csv") if c["order"] == "17"], "sparse")
    doc = rows(REPORT / "V/ledger.csv")[16]
    check(
        (doc["commands_sent"], doc["first_drive_count"], doc["proxy_count"], doc["at42"])
        == ("10", "8", "2", "0"),
        "sealed",
    )
    bank = defaultdict(list)
    for z in rows(root / "window.csv"):
        bank[z["name"]].append(z)
    meta = rows(root / "first_close.csv")
    prior = {z["name"]: z for z in rows(REPORT / "pickup/first_pick.csv")}
    sources = {z["name"]: z for z in rows(root / "inputs.csv")}
    check(
        len(bank) == len(meta) == len(sources) == 71
        and Counter(z["group"] for z in meta) == dict(D=32, V=17, J1=22),
        "coverage",
    )
    check([z["name"] for z in meta if z["first_grasp_alarm"] == "1"] == ["V-17"], "first alarm")
    public = {}
    for q in ("D", "V", "J1"):
        public[q] = {
            k.get("key", k.get("path")): k.get("file_sha256", k.get("sha256"))
            for k in rows(
                REPORT / q / "raw_index.csv"
                if q != "J1"
                else REPORT.parent / "r36_joint/results/evidence/raw_index.csv"
            )
        }
    zref = bank["V-17"]
    below = {}
    for m in meta:
        seq = bank[m["name"]]
        src = {
            k: h for k, h in sources[m["name"]].items() if k not in ("name", "run") and h != "NA"
        }
        check(
            digest(src) == m["source_digest"]
            and all(public[m["group"]][m["run"] + "/" + f] == h for f, h in src.items()),
            "file link",
        )
        check([int(z["dt_ms"]) for z in seq] == list(range(-300, 50, 2)), "matched clock")
        check(
            all(
                int(r["pads"]) == 0 and float(r["padL_xy_mm"]) > 0 and float(r["padR_xy_mm"]) > 0
                for r in seq
            ),
            "pad scope",
        )
        overlap = [
            int(z["dt_ms"]) for z in seq if min(float(z[k]) for k in ("padL_z_mm", "padR_z_mm")) < 0
        ]
        if overlap:
            below[m["name"]] = overlap[0]
        g = prior[m["name"]]
        check(
            abs(float(g["ref_end_mm"]) - float(m["ref_end_mm"])) < 1e-6
            and int(m["close_ms"]) == int(g["close_rx_ms"])
            and abs(float(g["wrist_after_rx_48ms"]) - float(seq[-1]["wrist_mm"])) < 1e-6
            and abs(float(m["down_sum_mm"]) - float(m["first_ref_mm"]) + float(m["ref_end_mm"]))
            < 1e-6,
            "G4 continuity",
        )
        for j, r in enumerate(seq[5:], 5):
            for k in ("tcp", "wrist"):
                check(
                    abs(
                        (float(r[k + "_mm"]) - float(seq[j - 5][k + "_mm"])) * 100
                        - float(r[k + "_rate_mm_s"])
                    )
                    < 2e-6,
                    "velocity",
                )
        for count, scope in [(151, "at_close"), (175, "full")]:
            err = []
            for key, scale in zip(
                (
                    "wrist_mm",
                    "tcp_mm",
                    "wrist_rate_mm_s",
                    "tcp_rate_mm_s",
                    "mean_slide_mm",
                    "tcp_to_ref_mm",
                ),
                (10, 10, 100, 100, 5, 30),
                strict=True,
            ):
                err.extend(
                    ((float(a[key]) - float(b[key])) / scale) ** 2
                    for a, b in zip(seq[:count], zref[:count], strict=True)
                )
                if key in ("mean_slide_mm", "tcp_to_ref_mm"):
                    match = math.sqrt(math.fsum(err) / len(err))
                    field = scope + ("_no_ref" if key == "mean_slide_mm" else "_all")
                    check(abs(float(m[field]) - match) < 1e-8, "distance")
    check(below == {"D-05": 20, "D-06": -74, "D-07": 20, "D-08": 16}, "geometry")
    for groups in [("D", "V"), ("J1",)]:
        eligible = [r for r in meta if r["group"] in groups and r["first_grasp_alarm"] == "0"]
        for col in ["first_pad_ms", "both_ms"]:
            v = [int(w[col]) for w in eligible]
            print(groups, col, len(v), min(v), max(v))
        for col in ["at_close_all", "full_all", "at_close_no_ref", "full_no_ref"]:
            print(col, min(eligible, key=lambda w: (float(w[col]), w["name"]))["name"])
    print(
        "S1",
        len(cmds),
        "commands",
        len(bank) * 175,
        "matched samples",
        "lower pad reaches table plane",
        below,
    )


if __name__ == "__main__":
    audit()
