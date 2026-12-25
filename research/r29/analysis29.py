"""Keep outcomes, independent physics truth and session decisions in separate columns."""

import csv

import numpy as np
from paired import encode, load, norm, obj
from session29 import Contract
from sweep29 import o, out, prior


def matched(x, y):
    if not x["done"] or not y["done"]:
        return {"matched": False, "reason": "short"}
    da = norm(np.subtract(x["reset"][:3], y["reset"][:3])) * 1e3
    dp = norm(np.subtract(x["initial"], y["initial"]))
    dq = np.max(np.abs(np.subtract(x["q"], y["q"])))
    return dict(
        matched=bool(da < 2 and dp <= 3 and dq <= 0.04),
        reset=da,
        tcp=dp,
        q=dq,
        benefit_mm=x["tail_peak_mm"] - y["tail_peak_mm"],
        cost_deg=y["tail_peak_deg"] - x["tail_peak_deg"],
        clean=x["end"] == y["end"] == "complete",
    )


def truth(v, h, phase, kind):
    if kind == "release":
        if phase == "active":
            return None
        return v["hold"]["position_1s"]
    if phase == "post":
        return False
    return v["tail_position_ok" if kind == "point" else "tail_pose_5deg_ok"]


def shadow(v, d):
    h = v["h"]
    raw = np.fromfile(out / (v["name"] + ".bin")).reshape(-1, 17)
    h -= int(raw[0, 0])
    r = tuple(v["reset"])
    log = (d / "island.log").read_text(errors="replace")
    ack = log.count("Trajectory tracking finished") >= v["paths"] > 0
    poses = np.c_[raw[:, 1:4], raw[:, 5:8], raw[:, 4]]
    records = []
    for phase, t in [("active", h - 1), ("post", h + 500)]:
        # 2 ms truth, controller-rate decimation on the very same historical geometry.
        w = poses[t - 500 : t + 1 : 5].tolist()
        for kind in ("point", "pose", "release"):
            expected = truth(v, h, phase, kind)
            contract = Contract("return", r, kind)
            result = contract.status(w, 0.01, phase == "post")
            last = norm(poses[t, :3] - r[:3]) <= 0.01
            records.append(
                dict(
                    run=v["name"],
                    phase=phase,
                    kind=kind,
                    truth=expected,
                    finished=ack,
                    frame=bool(last),
                    held=result is True,
                    may_request=expected is True and phase == "active",
                    screen=bool(result is True and phase == "active"),
                )
            )
    return records


def stats(records):
    return {
        k: dict(
            tp=sum(x[k] and x["truth"] is True for x in records),
            fp=sum(x[k] and x["truth"] is False for x in records),
            unknown_as_pass=sum(x[k] and x["truth"] is None for x in records),
            miss=sum(not x[k] and x["truth"] is True for x in records),
            wrong_candidate=sum(x[k] and not x["may_request"] for x in records),
        )
        for k in ("finished", "frame", "held")
    }


def agent(v, d):
    rows = []
    raw = np.fromfile(out / (v["name"] + ".bin")).reshape(-1, 17)
    poses = np.c_[raw[:, 1:4], raw[:, 5:8], raw[:, 4]]
    e = next((k for n, k, _ in v["events"][::-1] if n == "reset_OCS2"), None)
    for _, event, n, a, *_rest in v["agent"]:
        if event != "receipt":
            continue
        kind = a["contract"]["kind"]
        ix = e + n * 5 // 2 - int(raw[0, 0])
        if ix >= len(poses):
            continue
        interval = poses[ix - 500 : ix + 1].tolist()
        value = Contract("return", tuple(v["reset"]), kind).status(interval, 0.002, n >= 7082)
        if kind == "release" and n < 7282:
            value = None
        rows.append(
            dict(
                n=n,
                k=e + n * 5 // 2,
                kind=kind,
                active=a["active"],
                online=a["success"],
                truth=value,
                permitted=a["next_skill"],
                error_complete=a["success"] is True and value is not True,
                peak=max(norm(poses[ix - 500 : ix + 1, :3] - v["reset"][:3])) * 1000,
            )
        )
    s = dict(
        receipts=rows,
        decisions=[v[2:] for v in v["agent"] if v[1] in ("withdraw", "choice", "after_hold")],
    )
    if v["done"]:
        p = load(d)[0][:, 91:94] * 1e3
        i = e + 6320 * 5 // 2
        s.update(
            displacement=p[i + 1750] - p[i],
            dwell=max(norm(p[i - 500 : i + 1] - np.array(v["reset"][:3]) * 1000)),
            successor=[x for x in v["moves"] if x["n"] == 6320],
        )
    return s


def main():
    ledger = []
    fail = {}
    pairs = {}
    shadow_rows = []
    line = {}
    decisions = {}
    old = {}

    def add(group, name, n, status, **kw):
        ledger.append(dict(group=group, name=name, ticks=n, status=status, **kw))

    for name in ("legacy", "guarded", "guarded2", "legacy2"):
        u = obj(o / "wire" / name / "events.json")[-3]
        add("G", name, 0, u[1], old_policies=u[-1])
    b = obj(o / "B1.json")
    for name, x in b["data"].items():
        add(
            "fork",
            name,
            len(load(o / "fork" / name)[0]),
            "complete",
            B_mm=x["rms"],
            min_mm=obj(out / ("fork-" + name + ".json"))["net_mm"],
        )
    for name, x in obj(o / "B1-stop.json").items():
        add("stop", name, x["n"], "complete" if x["full"] else "B envelope", sweep=x["sweep"])
        if not x["full"]:
            fail[name] = "B envelope during HOLD, incomplete tail"
    for path in sorted((o / "measures").glob("*.json")):
        v = obj(path)
        group, key = v["name"].split("-", 1)
        if group == "past":
            continue
        if group == "prior":
            old[key] = v
        else:
            line[key] = v
        d = (prior if group == "prior" else o) / "line" / key
        if v["done"] and (group == "prior" or key.startswith("B")):
            shadow_rows.extend(shadow(v, d))
        if group == "prior":
            continue
        status = v["end"]
        ev = obj(d / "events.json")
        if status != "complete":
            u = (d / "island.log").read_text(errors="replace").strip().splitlines()
            status = "post-run timeout" if v["done"] else "interrupted"
            fail[key] = dict(
                last=u[-5:],
                completed_physics=v["done"],
                command_tail=(obj(d / "commands.json") or [[]])[-1][:4],
                paths=v["paths"],
            )
        denied = [x for x in v["admissions"] if x[-1]]
        if denied:
            fail[key + "-denial"] = denied
        if v["agent"]:
            decisions[key] = agent(v, d)
            if any(q["error_complete"] for q in decisions[key]["receipts"]):
                fail[key + "-receipt"] = "premature release report, old intent disabled"
        add(
            "ROS",
            key,
            v["n"],
            status,
            installed=sum(x[1] == "submit" for x in ev),
            paths=v["paths"],
            eligible=v.get("B_count"),
            peak_mm=v.get("tail_peak_mm"),
            theta=v.get("tail_peak_deg"),
            axis=v.get("axis_peak"),
            pass_point=v.get("tail_position_ok"),
            pass_pose=v.get("tail_pose_5deg_ok"),
            min_mm=obj(out / (v["name"] + ".json"))["net_mm"],
            sweep=(v.get("hold") or {}).get("max_tcp_excursion_from_request_mm"),
            exit_ms=(v.get("hold") or {}).get("first_outside_ms"),
            ref_mm=v.get("path_mm"),
            physical_mm=v.get("position_path"),
            wall=v.get("wall"),
            denials=str(denied),
        )
    for k in [*line]:
        if k.endswith("Y") and (k.startswith("B") or k in ("V2Y", "VaY", "VbY", "VcY", "VdY")):
            for x in "RDQ":
                j = k[:-1] + x
                if j in line:
                    pairs[j + "-" + k] = matched(line[j], line[k])
    for k in old:
        if k.endswith("Y"):
            pairs[k] = matched(old[k[:-1] + "R"], old[k])
    early = {}
    for p in sorted((o / "early").glob("*/comparison.json")):
        v = obj(p)
        early[v["name"]] = v
        add(
            "B3",
            v["name"],
            v["n"],
            "complete",
            sweep=v["hold"]["sweep"],
            exit_ms=v["hold"]["first_ms"],
        )
    with (o / "Ledger.csv").open("w", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, list(dict.fromkeys(k for row in ledger for k in row)))
        w.writeheader()
        w.writerows(ledger)
    for k, x in dict(agent=decisions, shadow=shadow_rows, pairs=pairs, failures=fail).items():
        (o / (k + ".json")).write_text(encode(x))
    z = dict(
        ticks=sum(v["ticks"] for v in ledger),
        line=list(line),
        early=list(early),
        original=[k for k in line if k.startswith("B")],
        physical=sum(v["done"] for v in line.values()),
        complete=sum(v["end"] == "complete" for v in line.values()),
        paths=sum(v["paths"] for v in line.values()),
        B1=[b["pairs"][f"N{j}P{j}"]["delta"] for j in [0, 2, 3]],
        decisions=list(decisions),
    )
    for title, group in [("historical", "prior-"), ("locked", "line-B")]:
        rows = [x for x in shadow_rows if x["run"].startswith(group)]
        z[title] = dict(n=len(rows), **stats(rows))
    (o / "results.json").write_text(encode(z))
    print(encode(z))


if __name__ == "__main__":
    main()
