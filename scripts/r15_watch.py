"""No transport: inspect the installed watchdog, compare old prefixes and project windows."""

import math
from pathlib import Path

from r7_common import R6, WS, lines, read, require, rows, sha, write
from r13_registry import NODE, ORIGINAL
from r14_score import runpath
from r15_audit import OUT, PREV
from wbc_prefix import installed, preview

from rua.evaluation.r2 import table


def clock_cases():
    for name, mode, commands, arm_ms, check, sim, expected in [
        ("unarmed", "WBC", [], 0, 900, 0, "WAIT_FIRST"),
        ("pause_before", "WBC", [0], None, 499.999, 0, "ACTIVE"),
        ("boundary", "WBC", [0], None, 500, 0, "ACTIVE"),
        ("after", "WBC", [0], None, 500.001, 0, "HOLD"),
        ("no_checks_during_pause", "WBC", [0], None, None, 0, "NO_CHECK"),
        ("first_resume", "WBC", [0], None, 800, 0, "HOLD"),
        ("no_new_command", "WBC", [0], None, 510, 50, "HOLD"),
        ("old_state_reread", "WBC", [0], None, 650, 0, "HOLD"),
        ("duplicate_accepted_by_callback", "WBC", [0, 450], None, 650, 0, "ACTIVE"),
        ("mode_time_only", "WBC", [0], 400, 650, 0, "ACTIVE"),
        ("already_holding", "HOLD", [0], None, 750, 0, "OUTSIDE"),
        ("ocs2_timeout", "OCS2", [0], None, 750, 25, "HOLD"),
    ]:
        last = max([*commands, arm_ms] if arm_ms is not None else commands)
        status = (
            "NO_CHECK"
            if check is None
            else "OUTSIDE"
            if mode not in ("OCS2", "WBC")
            else "WAIT_FIRST"
            if not commands
            else "HOLD"
            if check - last > 500
            else "ACTIVE"
        )
        require(status == expected, name)
        yield dict(
            kind="OFFLINE_CLOCK",
            case=name,
            mode=mode,
            command_ms=commands,
            mode_ms=arm_ms,
            check_ms=check,
            sim_ms=sim,
            output=status,
        )


def inspect(folder, planner):
    run = runpath(folder)
    events = lines(run / "ros.jsonl")
    sim = table(run, "sim2")
    arm = sim[sim[:, 3] == 8]
    actual = sim[(sim[:, 3] == 9) & (sim[:, 4] == 1)]
    hold = next(t for t, k, v in events if k == "key" and v == "2")
    wbc = next(t for t, k, v in events if k == "mode" and v == "WBC")
    request = next(t for t, k, v in events if k == "key" and v == "5")
    last_m = sim[(sim[:, 3] == 5) & (sim[:, 1] < hold)][-1]
    arm = arm[arm[:, 1] < hold]
    last_a = actual[-1]
    used = arm[arm[:, 4] == last_a[5]][-1]
    cycle = last_a[86]
    earlier = sim[(sim[:, 3] == 3) & (sim[:, 86] == cycle)]
    w = next(v for t, k, v in events if k == "precheck")
    bound = preview(w, planner)
    win = bound["effective"]
    require(
        len(win) == 26
        and all(
            len(x) == len(y) >= 41
            and abs(x[-1] - x[0] - 2) < 1e-6
            and all(a < b for a, b in zip(x, x[1:], strict=False))
            for x, y in win
        ),
        "window size",
    )

    def distance(v):
        return math.dist(bound["M"][:3], v[:3]) * 1000

    def max_dist(a):
        return max(map(distance, a))

    ee = next((v for t, k, v in events if t >= wbc and k == "ee" and v[2]), None)
    early = next(
        (v for t, k, v in events if k == "policy_window" and t >= wbc and len(v[1]) == 1), None
    )
    last_disabled = next(
        (v for t, k, v in reversed(events) if k == "ee" and t < wbc and v[2] == 0), None
    )
    enabled = [(t, v) for t, k, v in events if k == "ee" and wbc <= t < hold and v[2]]
    prior = bound["R"]
    first_over = next((t for t, v in enabled if math.dist(v[1][:3], prior[:3]) > 0.010), None)
    first_entry = next(t for t, k, v in events if k == "phase" and v == "B_hold")
    before = [
        (t, v) for t, k, v in events if k == "policy_window" and t < first_entry and len(v[1]) == 1
    ]
    observed = next(((t, v) for t, v in enabled if before and t >= before[0][0]), None)
    early_path = None
    if observed:
        early_path = preview(
            dict(actual=observed[1][1], controller=observed[1][0], reference_window=before[0][1]),
            planner,
        )
    first_window = win[0][1]
    bracket_end = sim[(sim[:, 3] == 6) & (sim[:, 86] == cycle)]
    return dict(
        slot=folder.name,
        run=run.name,
        request=request,
        mode_native=last_m[1],
        mode_received=wbc,
        arm_rx=arm[-1, 1],
        last_arm_seq=int(arm[-1, 4]),
        last_use=last_a[1],
        used_seq=int(last_a[5]),
        used_rx=used[1],
        last_use_cycle=int(cycle),
        watchdog_exact="UNKNOWN",
        cycle_read=earlier[0, 1] if len(earlier) else "UNKNOWN",
        first_apply=actual[0, 1],
        hold_request=hold,
        cycle_after_check=bracket_end[0, 1] if len(bracket_end) else "UNKNOWN",
        first_eligible_stage=first_entry,
        first_over_vs_standing_reference=first_over,
        disabled_to_R_mm=math.dist(last_disabled[1][:3], prior[:3]) * 1000
        if last_disabled
        else "UNKNOWN",
        earliest_pair=observed[0] if observed else "UNKNOWN",
        first_ee_time=ee[0] if ee else "UNKNOWN",
        early_separation_mm=math.dist(ee[1][:3], early[1][0][:3]) * 1000
        if ee and early
        else "UNKNOWN",
        prior_mm=distance(bound["R"]),
        first_point_mm=distance(win[0][1][0]),
        second_point_mm=distance(win[0][1][1]),
        first_window_mm=max_dist(first_window),
        min_points=min(len(t) for t, v in win),
        max_points=max(len(t) for t, v in win),
        early_window_max_mm=1000 * max(early_path["offsets_m"]) if early_path else "UNKNOWN",
        early_in_standing=bool(observed and observed[0] >= first_entry),
        full_preview_stamp=w["controller"],
        renewal_mm=max_dist(win[1][1]),
        max_all_mm=1000 * max(bound["offsets_m"]),
        windows=len(win),
        points=bound["full_samples"],
        within_10mm=max(bound["offsets_m"]) <= 0.010,
        actual_json_sends=sum(k == "send" for t, k, v in events),
        install="UNOBSERVED",
        renew_receipt="UNOBSERVED",
        active_cancel="UNOBSERVED",
    )


def main():
    dest = OUT / "W"
    source = WS / "src/ctrl/rl_sar/src/rl_sar/src/rl_sim_mujoco.cpp"
    text = source.read_text()
    provider = read(R6 / "provider.json")
    require(
        "std::chrono::steady_clock::now() - received > kArmCommandTimeout" in text
        and "kArmCommandTimeout = std::chrono::milliseconds(500)" in text
        and "const bool stale = valid &&" in text
        and sha(ORIGINAL) == NODE,
        "watchdog source",
    )
    planner = installed(provider)
    samples = [inspect(PREV / k, planner) for k in ("D0", "X1", "X2", "Q-D", "Q-A")]
    dest.mkdir(exist_ok=True)
    write(
        dest / "loaded.json", {str(x): sha(x) for x in (source, ORIGINAL, Path(planner.__file__))}
    )
    rows(dest / "watchdog_matrix.csv", clock_cases())
    rows(dest / "real_prefix.csv", samples)
    print(samples[0])


if __name__ == "__main__":
    main()
