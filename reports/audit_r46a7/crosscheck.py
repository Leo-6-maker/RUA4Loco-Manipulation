"""Audit the pinned public A6 tables and reproduce three validator counterexamples.

Usage: python -I -B crosscheck.py A6_ROOT C7_ROOT
No native launch, package import, unpinned code execution or archive write.
"""

import csv
import hashlib
import json
import re
import struct
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from statistics import median

A6 = "dc8078b351201d0b891900b5ccaceaff9cca4785"
C7 = "fe3cfbf9bc7846760245ad632076b2dde5086416"
ARM = "LIFT_handoff"


def checked(path, sha):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(f"Unexpected bytes at {path}. Use LF git archive of the pinned commit.")
    return data.decode("utf-8")


def verifier_probes(src):
    # Isolate only the reviewed, hash-bound definitions. No plant or policy imports.
    fork = checked(
        src / "fork_audit.py", "99adc93ebd7772389564e2ed4b3727af47a12f9c9f9e23f271e82a15d988dbad"
    ).splitlines()
    feed = checked(
        src / "shadow_a62.py", "97520055bfdcbaed17cd2c679b0a3b1b32955b79266ed32ca1213030643651ab"
    ).splitlines()
    env = dict(dataclass=dataclass, hashlib=hashlib, rec={"proposals": [{}]}, raw_feeds=[0])
    exec("\n".join(fork[33:129]), env)
    exec("\n".join(line[4:] for line in fork[149:158]), env)
    record = env["PacketRecord"]
    a = record(10, "TEST", 1, 1000, (1.0, 1000.0, 0.0, 0.03, 0.0, 0.0, 0.45), "sent")
    b = record(10, "TEST", 1, 1000, (*a.packet[:3], 0.030000000001, *a.packet[4:]), "sent")
    assert a.packet != b.packet
    verify = env["verify_ordered_packet_stream"]
    fmt = struct.Struct("<52dQ")

    class Partial:
        def read_bytes(self):
            return bytes(fmt.size + 1)

    env.update(Path=Path, FEED_BIN_SIZE=fmt.size, FEED_BIN_FMT=fmt)
    exec("\n".join(feed[45:55]), env)
    return {
        "different_doubles_pass": verify([a], [b], env["StreamExitStatus"](True)).ok,
        "one_record_without_terminal_passes": verify([a], [a], env["real_exit"]).ok,
        "partial_feed_tail_discarded": len(env["_read_feed"](Partial())) == 1,
    }


def read_table(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def index(rows):
    out = {r["block_id"]: r for r in rows}
    assert len(rows) == len(out) == len({r["run_id"] for r in rows})
    return out


def select(votes):
    first = {}
    for r in sorted(votes, key=lambda x: int(x["tick"])):
        first.setdefault(r["block_id"], r)
    groups = defaultdict(list)
    for k, r in first.items():
        group = "no_handoff_ctrl"
        if r["vote_handoff"] == "1":
            group = "handoff_ge36p5s" if int(r["task_rel_ms"]) >= 36500 else "handoff_lt36p5s_ctrl"
        rank = hashlib.sha256(("R46A6-v1|" + r["run_id"]).encode()).hexdigest()
        groups[group + "__d" + r["delay_ms"]].append((rank, k))
    selected = []
    for name, n in (("handoff_ge36p5s", 3), ("handoff_lt36p5s_ctrl", 2), ("no_handoff_ctrl", 1)):
        for ms in ("0", "40"):
            key = name + "__d" + ms
            selected.extend((rank, block, key) for rank, block in sorted(groups[key])[:n])
    return first, selected


def stats(xs):
    vals = list(xs)
    return [min(vals), median(vals), max(vals)]


def audit(a, c):
    p = a / "reports/r46a_relift"
    protocol = checked(
        p / "PROTOCOL.md", "12b2ed789ac917eb8e384d75557414ded86e53caa8c9b0c3b6d99c3c8d1b39e0"
    )
    locks = re.findall(r"\x60((?:research|reports)/.*?)\x60 \| \x60([a-f0-9]{64})\x60", protocol)
    assert len(locks) == 11
    for path, sha in locks:
        checked(a / path, sha)
    c7 = c / "reports/r46c_onset/C7_DRAFT.csv"
    checked(c7, "3c6cccdf1526da4f32976587ce007d3f884c39270a7c7db10b349a0314e517fa")
    c7_sources = {r["source"] for r in read_table(c7)}
    votes = [
        r
        for r in read_table(p / "visible_votes.csv")
        if r["rule"] == ARM and r["n_completed_lift"] not in ("NA", "", "0")
    ]
    first, selected = select(votes)
    plan = read_table(p / "sync_draft_candidates.csv")
    assert selected == [(r["selection_sha256"], r["block_id"], r["stratum"]) for r in plan]
    prefix = index(read_table(p / "prefix_check.csv"))
    cells = read_table(p / "sync_draft_24cells.csv")
    assert len(plan) == len(prefix) == 12 and len(cells) == 24
    assert len(c7_sources) == 16 and not c7_sources.intersection(prefix)
    for i, r in enumerate(plan):
        k = r["block_id"]
        f = prefix[k]
        v = first[k]
        assert r["fork_tick"] == v["tick"] == f["fork_tick"]
        assert int(f["fork_step"]) == int(f["origin_step"]) + 5 * int(f["fork_tick"])
        assert r["vote_handoff"] == v["vote_handoff"] == f["vote_handoff"]
        assert r["run_id"] == v["run_id"] == f["run_id"]
        assert (f["lh_fork_op"] == "0") == (v["vote_handoff"] == "1")
        for j, arm in enumerate(("V", ARM) if i % 2 == 0 else (ARM, "V")):
            cell = cells[2 * i + j]
            assert (int(cell["slot"]), int(cell["position"]), cell["arm"]) == (
                2 * i + j + 1,
                j + 1,
                arm,
            )
            for field in (
                "block_id",
                "run_id",
                "delay_ms",
                "fork_tick",
                "relative_rl_phase",
                "candidate_id",
            ):
                assert cell[field] == r[field] == f[field]
            assert cell["prefix_sha256"] == f["prefix_sha256"]
            assert (
                cell["fork_payload_sha256"]
                == f["v_fork_payload_sha256" if arm == "V" else "lh_fork_payload_sha256"]
            )
            assert (cell["authorization"], cell["launches"], cell["result"]) == (
                "NONE",
                "0",
                "NOT_RUN",
            )
    # Outcome join starts here. Never use the resulting fields to change selection.
    score = index(read_table(p / "score_only.csv"))
    timeline = index(read_table(p / "b_timeline.csv"))
    lift = index(read_table(p / "lift_state_audit.csv"))
    unc = index(read_table(p / "uncovered_relift_fails.csv"))
    assert score.keys() == timeline.keys()
    assert set(lift) == {k for k, r in first.items() if r["vote_handoff"] == "1"}
    for table in (timeline, first, prefix, lift, unc):
        assert all(score[k]["run_id"] == v["run_id"] for k, v in table.items())
    for k, r in lift.items():
        assert r["v_at42"] == score[k]["v_at42"] == timeline[k]["at42"]
        assert score[k]["lift_handoff_gt_lifted_ok"] == "1"
        assert int(timeline[k]["ca_to_pp_tick"]) == int(r["orig_ca_tick"]) + 1
        assert (
            int(score[k]["lift_handoff_gt_lift_dur_so_far_ms"])
            == int(r["handoff_tick"]) * 10 - int(timeline[k]["true_relift_ms"]) + 2
        )
        for suffix in ("handoff", "orig_ca"):
            assert (
                abs(610 - float(r[f"ee_z_{suffix}_mm"]) - float(r[f"pre_place_dz_{suffix}_mm"]))
                < 0.011
            )
    sl = {k for k, r in score.items() if r["template"] == "SL"}
    fail = {k for k in sl if score[k]["v_at42"] == "0"}
    relift_fail = {k for k in fail if timeline[k]["true_relift_ms"] != "NA"}
    exposed = sl & lift.keys()
    ok = exposed - fail
    assert relift_fail - exposed == set(unc)
    assert all(r["gt_pad"] == "3" and r["gt_sup"] == "0" for r in unc.values())
    gt_misses = sorted(k for k, r in unc.items() if r["gt_lifted_ok_at_eval"] == "1")
    triggered = [k for k in prefix if k in lift]
    budget = {}
    for k in triggered:
        if k not in fail:
            continue
        ms = timeline[k]["delay_ms"]
        peers = [timeline[x] for x in ok if timeline[x]["delay_ms"] == ms]
        times = [int(v["last_detach_ms"]) - int(v["dp_enter_ms"]) for v in peers]
        remaining = 42000 - int(timeline[k]["dp_enter_ms"])
        shift = int(lift[k]["saved_to_ca_ms"])
        budget[k] = dict(
            delay_ms=int(ms),
            remaining_ms=remaining,
            historical_ca_gap_ms=shift,
            if_fully_shifted_ms=remaining + shift,
            peer_n=len(peers),
            peer_descent_entry_to_pad_loss_ms=stats(times),
            gap_to_peer_min_plus_200ms=min(times) + 200 - remaining - shift,
        )
    return {
        "agy": A6,
        "codex": C7,
        "matched_protocol_hashes": len(locks),
        "votes_with_completed_lift": len(votes),
        "unique_sources_evaluated": len(first),
        "integer_age_ms": dict(Counter(v["int_tick_age_ms"] for v in votes)),
        "eligible_age_disagreements": sum(
            (0 <= float(v["vis_age_ms"]) <= 50) != (0 <= int(v["int_tick_age_ms"]) <= 50)
            for v in votes
        ),
        "all_sources": len(score),
        "sl": len(sl),
        "sl_fail": len(fail),
        "sl_relift_fail": len(relift_fail),
        "sl_trigger_history_delivered": len(ok),
        "sl_trigger_history_failed": len(exposed & fail),
        "sl_trigger_history_delivered_but_J0": sum(score[k]["v_J"] == "0" for k in ok),
        "trigger_count_including_transfer": len(lift),
        "height_qualified_misses": {k: float(unc[k]["tcp_z_mm"]) for k in gt_misses},
        "historical_V_min_median_max": {
            f: stats(float(r[f]) for r in lift.values())
            for f in (
                "table_b_obb_clear_handoff_mm",
                "cube_spd_handoff_mm_s",
                "cube_spd_orig_ca_mm_s",
                "pre_place_dz_handoff_mm",
                "pre_place_dz_orig_ca_mm",
                "saved_to_ca_ms",
            )
        },
        "second_lift_request_dz_mm": stats(float(first[k]["v_dz_mm"]) for k in lift),
        "at_actual_V_pre_place_proposal_610_minus_tcp_mm": stats(
            round(610 - float(timeline[k]["ca_to_pp_tcp_z_mm"]), 2) for k in lift
        ),
        "selected_sources_in_order": [k for _, k, _ in selected],
        "c7_source_overlap": len(set(prefix) & c7_sources),
        "reported_pre_fork_records": sum(int(f["pre_fork_packet_count"]) for f in prefix.values()),
        "historical_triggered_at42_J": dict(
            Counter(score[k]["v_at42"] + score[k]["v_J"] for k in triggered)
        ),
        "timing_sensitivity_not_a_physical_bound": budget,
        "original_verifier_false_acceptances": verifier_probes(a / "research/r46a_relift"),
    }


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 3:
        raise SystemExit("Run without -O and supply A6_ROOT C7_ROOT")
    print(json.dumps(audit(Path(sys.argv[1]), Path(sys.argv[2])), sort_keys=True, indent=2))
