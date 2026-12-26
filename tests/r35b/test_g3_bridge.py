"""Synthetic projection tests have no launch capability or A data dependency."""

import csv
import json
import subprocess
import sys

import pytest

from research.r35b.b2 import intake
from research.r35b.g3 import bridge

TASK = bridge.TASK


def synthetic(folder):
    """Minimal synthetic structure. Deliberately different file digests from the A package."""
    contract = dict(
        version=2,
        schema_version="r35a_g3_v2_1_contract",
        g3_policy_scope="frozen_H1_only",
        g3_testbed_scope="testbed34_original_short_120_step_HOLD_only",
        conventions=dict(
            clocks=dict(
                physics_hz=500,
                control_ipc_hz=100,
                deadline_tick=4200,
                origin_alignment="step = origin_step + 5 * tick",
                strict_42s_window_rel_steps="[20900, 21000)",
                claim_window_rel_steps="[5*claim_tick - 100, 5*claim_tick)",
            )
        ),
    )
    scene = "research/r34/scenes/scene_two_station.xml"
    simulator = dict(
        seed=0,
        phase=0,
        shift=0,
        arm="H1",
        layout="parallel",
        layout_legacy_alias="parallel_two_station",
        required_policy_for_g3="frozen_H1",
        required_testbed="testbed34",
        scene_file=scene,
        scene_file_sha256=intake.digest(intake.ROOT / scene),
        init_grip=0.044,
        extend_hold=False,
        extra_cycles=0,
        disturbance_lines=intake.SCRIPTS["F7"],
        disturbance_lines_sha256=intake.sha(("\n".join(intake.SCRIPTS["F7"]) + "\n").encode()),
    )
    public = dict(
        task_id=TASK,
        layout="parallel",
        obs_mode="oracle",
        duration_ticks=4200,
        public_task=dict(slot_b_xy=[0.425, 0.9]),
    )
    inputs = dict(
        schema_version="r35a_g3_v2_1_inputs",
        g3_online_tasks=[dict(task_slot_id=TASK, policy_visible=public, simulator_only=simulator)],
    )
    expected = dict(
        allocation_class="independent_time_refusal",
        origin_step=5750,
        fork_tick=3137,
        fork_step=21435,
        hold_steps=120,
        remaining_s=10.63,
        d3_t_need_s=10.8,
        refusal_reason=intake.F7_REASON,
        hold_start_step=21435,
        hold_end_step_exclusive=21555,
        floor_contact_at_refusal=False,
        table_b_support_during_hold_120=True,
        pad_contacts_zero_during_hold_120=True,
        four_feet_during_hold_120=True,
        claimed_success=False,
        aborted=True,
        safety_stop=False,
        at42_window_status="NA:truncated",
        at42=False,
        verified_claim42=False,
        must_not_credit_as_delivery_or_long_hold=True,
    )
    events = []
    missing = "missing_in_r34_events_csv"
    for i in range(126):
        tick = 3137 if i == 125 else i
        events.append(
            dict(
                seq=i,
                plant_event_tick=tick,
                plant_event_step=5750 + 5 * tick,
                sim_time_s_exact_str=str((5750 + 5 * tick) / 500),
                request_id=1001 + i,
                event="release" if i == 125 else "cancel" if i >= 122 else "grip",
                post_exec_epoch=1 + max(0, i - 121),
                proposed_epoch=missing,
                receive_step=missing,
                applied_step=missing,
                cmd_vec_exact_str=["0"] * 3,
                dur_exact_str="0",
                grip_exact_str="0",
            )
        )
    judge = dict(
        schema_version="r35a_g3_v2_1_judge",
        task_slot_id=TASK,
        expected_judge_assertions=expected,
        lossless_reference_events=dict(total_events=126, truncated=False, events=events),
    )
    for name, obj in zip(intake.A_FILES[:3], (contract, inputs, judge), strict=True):
        (folder / name).write_bytes(json.dumps(obj).encode())
    with (folder / "trace_hashes.csv").open("w", encoding="utf-8", newline="") as fp:
        w = csv.writer(fp, lineterminator="\n")
        w.writerow("id stream start end columns count order sha256".split())
        for name, segment in intake.SLICES.items():
            w.writerow([TASK, *segment, "<f8", bridge.SEGMENTS[name]])
    return synthetic_review(folder)


def synthetic_review(folder):
    review = bridge._template(bridge.A_SHA, "b" * 40, "c" * 40)
    review["files"] = {k: intake.digest(folder / k) for k in intake.A_FILES}
    return review


def test_approved_selector_mapping_synthetic_projection_cannot_be_substituted(tmp_path):
    review = synthetic(tmp_path)
    assert bridge._inspect(tmp_path, review) == bridge.SEGMENTS
    with pytest.raises(ValueError, match="digest"):
        bridge.make_review(tmp_path, bridge.A_SHA, "b" * 40, "c" * 40)
    with pytest.raises(ValueError, match="review mismatch"):
        bridge.validate(tmp_path, review)
    with pytest.raises(ValueError, match="A source"):
        bridge.make_review(tmp_path, "d" * 40, "b" * 40, "c" * 40)


@pytest.mark.parametrize(
    "edit",
    [
        "contract_version",
        "testbed",
        "seed",
        "arm",
        "layout",
        "trigger",
        "script_digest",
        "public_leak",
        "task_alias",
        "hold",
        "estimate",
        "tick",
        "end",
        "extra_task",
        "new_credit",
        "reorder",
        "truncate",
        "control_alias",
        "fake_time",
        "target",
        "seed_bool",
    ],
)
def test_reject_semantic_mismatch_even_with_new_digests(tmp_path, edit):
    synthetic(tmp_path)
    contract, inputs, judge = (intake.load(tmp_path / k) for k in intake.A_FILES[:3])
    sim = inputs["g3_online_tasks"][0]["simulator_only"]
    public = inputs["g3_online_tasks"][0]["policy_visible"]
    truth = judge["expected_judge_assertions"]
    events = judge["lossless_reference_events"]["events"]
    if edit == "contract_version":
        contract["version"] = 1
    elif edit == "testbed":
        sim["required_testbed"] = "testbed35a"
    elif edit == "seed":
        sim["seed"] = 1
    elif edit == "seed_bool":
        sim["seed"] = False
    elif edit == "arm":
        sim["required_policy_for_g3"] = "frozen_H0"
    elif edit == "layout":
        sim["layout_legacy_alias"] = "L"
    elif edit == "trigger":
        sim["disturbance_lines"][1] = sim["disturbance_lines"][1].replace("start 0", "start 1")
        sim["disturbance_lines_sha256"] = intake.sha(
            ("\n".join(sim["disturbance_lines"]) + "\n").encode()
        )
    elif edit == "script_digest":
        sim["disturbance_lines_sha256"] = "0" * 64
    elif edit == "public_leak":
        public["judge"] = truth
    elif edit == "task_alias":
        public["task_id"] = "g3_task_03"
    elif edit == "hold":
        sim["extend_hold"] = True
    elif edit == "estimate":
        truth["d3_t_need_s"] = 10.63
    elif edit == "tick":
        truth["fork_tick"] = 3136
    elif edit == "end":
        truth["hold_end_step_exclusive"] = 21554
    elif edit == "extra_task":
        inputs["g3_online_tasks"] *= 2
    elif edit == "new_credit":
        truth["verified_claim42"] = True
    elif edit == "reorder":
        events[1], events[2] = events[2], events[1]
    elif edit == "truncate":
        events.pop()
    elif edit == "control_alias":
        events[2]["proposed_epoch"] = 1
    elif edit == "fake_time":
        events[5]["sim_time_s_exact_str"] = "nan"
    elif edit == "target":
        public["public_task"]["slot_b_xy"][0] = 0.5
    for k, obj in zip(intake.A_FILES[:3], (contract, inputs, judge), strict=True):
        (tmp_path / k).write_bytes(json.dumps(obj).encode())
    with pytest.raises(ValueError):
        bridge._inspect(tmp_path, synthetic_review(tmp_path))


@pytest.mark.parametrize(
    "edit",
    [
        "missing",
        "duplicate",
        "unknown",
        "reorder",
        "other_task",
        "end",
        "order",
        "blank",
        "extra_column",
        "fake_hash",
        "swap_stream",
        "include_wall",
    ],
)
def test_reject_csv_mismatch_even_with_new_digests(tmp_path, edit):
    synthetic(tmp_path)
    file = tmp_path / "trace_hashes.csv"
    data = file.read_text().splitlines()
    if edit == "missing":
        data.pop()
    elif edit == "duplicate":
        data.append(data[1])
    elif edit == "unknown":
        data.append(data[1].replace("states", "other"))
    elif edit == "other_task":
        data.append(data[1].replace(TASK, "g3_task_05"))
    elif edit == "reorder":
        data[1], data[2] = data[2], data[1]
    elif edit == "end":
        data[1] = data[1].replace("21435", "21434")
    elif edit == "order":
        data[1] = data[1].replace("<f8", ">f8")
    elif edit == "blank":
        data.append("")
    elif edit == "extra_column":
        data = [r + ",extra" for r in data]
    elif edit == "fake_hash":
        data[1] = data[1].replace(bridge.SEGMENTS["states_pre"], "0" * 64)
    elif edit == "swap_stream":
        data[-1] = data[-1].replace("ticks", "states")
    elif edit == "include_wall":
        data[-1] = data[-1].replace("0:3+4:24", "0:24")
    file.write_bytes(("\n".join(data) + "\n").encode())
    with pytest.raises(ValueError):
        bridge._inspect(tmp_path, synthetic_review(tmp_path))


@pytest.mark.parametrize("change", ["duplicate_key", "symlink", "hardlink", "extra_file"])
def test_unsafe_bundle(tmp_path, change):
    root = tmp_path / "bundle"
    root.mkdir()
    review = synthetic(root)
    file = root / "contract.json"
    if change == "duplicate_key":
        file.write_bytes(b'{"version":2,' + file.read_bytes()[1:])
        review = synthetic_review(root)
    if change == "symlink":
        other = file.rename(tmp_path / "linked")
        file.symlink_to(other)
    if change == "hardlink":
        (tmp_path / "second").hardlink_to(file)
    if change == "extra_file":
        (root / "code.py").write_bytes(b"")
    with pytest.raises(ValueError):
        bridge._inspect(root, review)


def test_public_commitment_only():
    p = subprocess.run(
        [sys.executable, "-I", "-B", str(bridge.HERE / "bridge.py")],
        text=True,
        capture_output=True,
        check=True,
    )
    assert "no launch authority" in p.stdout


@pytest.mark.parametrize(
    "field",
    [
        "a_sha",
        "b_sha",
        "integration_sha",
        "review_sha256",
        "selectors_sha256",
        "matrix_sha256",
        "launch_allowed",
        "version",
        "files",
        "segments",
        "selectors",
    ],
)
def test_forged_review_fails_before_projection(tmp_path, field):
    review = bridge._template(bridge.A_SHA, "b" * 40, "c" * 40)
    if field == "files":
        review[field]["inputs.json"] = "a" * 64
    elif field == "segments":
        review[field]["ticks_pre"] = "9" * 64
    elif field == "selectors":
        review[field]["seed"] = ["wrong_alias"]
    elif field == "launch_allowed":
        review[field] = True
    else:
        review[field] = "0" * 40
    with pytest.raises(ValueError, match="review mismatch|unreviewed A source|full commit"):
        bridge.validate(tmp_path, review)
