"""G3 v2.1 four-file receiver. Input verification never authorizes execution."""

import argparse
import csv
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from research.r35b.b2 import intake
from research.r35b.b2.intake import digest, load, require, same, sha

HERE = Path(__file__).resolve().parent
SELECTORS = HERE / "G3_selectors.json"
PUBLIC = intake.ROOT / "reports/r35b/g3/bridge.json"
A_SHA = "86633723fa9094428cf144719dab541d23bc6d63"
PLAN_SHA = "b3763674f077208a6e34db5df762e8b18a51eb81"
SELECTOR_SHA = "8ecbec13dfc25c819cdc4ff2a2b2dd4ac913aa8f5b7a388f05b2e573319e2bcb"
MATRIX_SHA = "7baa2cf7c8cf587022f5641f6de57dd29bdb5e1de41bfa761f6f16d800dc90e6"
A_DIRECTORY = "reports/r35a/g3_v2_1"
FILES = {
    "contract.json": "8085724a88500d2908b9338bbc2270d22182948678a2b2d961a7d6f2bd76bbf4",
    "inputs.json": "3b4d47e35aea7a30bcb9962b0888ee42bda8500cf5eef259d61c92b0499a18a1",
    "judge.json": "c4743417a23b9c284a8bf64524b88ec448ea160c6117726bfb9846f29ca4c8bf",
    "trace_hashes.csv": "7b4d5fd81759cd146fe1d2b23a560dfab99805bd1644a05268dce9c3f4054a53",
}
SEGMENTS = {
    "states_pre": "5ee9bcc67224360f0f86455bad3a031614bff3c27456f06fd19cf3a9b3032de3",
    "states_hold": "3dfbab471b8598e33f5265c8537aba770c3d1bedadd4dcc68f1fe61a34fe6f0a",
    "ticks_pre": "667132faa2e76886172b8820946dc40d3970653c18732331f34fb9252c420fb6",
}
TASK = "g3_task_04"


def commitment(data):
    return sha(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def mapping():
    require(digest(SELECTORS) == SELECTOR_SHA, "selector pin")
    m = load(SELECTORS)
    require(
        m["role"] == "schema_only_not_launch_approval" and m["target_bundle"] == A_DIRECTORY,
        "selector scope",
    )
    require(same(m["slices"], intake.SLICES), "selector slices")
    require(
        digest(intake.MATRIX) == MATRIX_SHA and same(load(intake.MATRIX), intake.allocation()),
        "matrix",
    )
    return m


def _template(a_sha, b_sha, integration_sha):
    require(a_sha == A_SHA, "unreviewed A source")
    for value in (b_sha, integration_sha):
        require(
            isinstance(value, str) and re.fullmatch("[a-f0-9]{40}", value) and int(value, 16),
            "full commit",
        )
    schema = mapping()
    doc = dict(
        schema="R35B-G3-bridge-v1",
        launch_allowed=False,
        plan_sha=PLAN_SHA,
        a_sha=a_sha,
        b_sha=b_sha,
        integration_sha=integration_sha,
        files=dict(FILES),
        matrix_sha256=MATRIX_SHA,
        selectors_sha256=SELECTOR_SHA,
        bridge_sha256=digest(HERE / "bridge.py"),
        bundle_sha256=commitment(FILES),
        segments=dict(SEGMENTS),
        selectors=schema["selectors"],
        trace_columns=schema["trace_columns"],
    )
    return dict(**doc, review_sha256=commitment(doc))


def _directory(root):
    require(
        root.is_dir() and not root.is_symlink() and root.resolve() == root.absolute(),
        "unlinked bundle",
    )
    require({f.name for f in root.iterdir()} == set(FILES), "exactly four files")
    for name in FILES:
        file = root / name
        require(
            file.is_file() and not file.is_symlink() and file.stat().st_nlink == 1,
            "linked or non-regular input",
        )


def _aliases(contract, inputs):
    require(
        contract["schema_version"] == "r35a_g3_v2_1_contract"
        and contract["g3_policy_scope"] == "frozen_H1_only"
        and contract["g3_testbed_scope"] == "testbed34_original_short_120_step_HOLD_only",
        "contract scope",
    )
    clocks = contract["conventions"]["clocks"]
    require(
        same(
            clocks,
            dict(
                physics_hz=500,
                control_ipc_hz=100,
                deadline_tick=4200,
                origin_alignment="step = origin_step + 5 * tick",
                strict_42s_window_rel_steps="[20900, 21000)",
                claim_window_rel_steps="[5*claim_tick - 100, 5*claim_tick)",
            ),
        ),
        "contract clocks",
    )
    require(
        inputs["schema_version"] == "r35a_g3_v2_1_inputs" and len(inputs["g3_online_tasks"]) == 1,
        "extra task",
    )
    task = inputs["g3_online_tasks"][0]
    require(
        task["task_slot_id"] == TASK
        and set(task) == {"task_slot_id", "policy_visible", "simulator_only"},
        "slot alias",
    )
    require(
        same(
            task["policy_visible"],
            dict(
                task_id=TASK,
                layout="parallel",
                obs_mode="oracle",
                duration_ticks=4200,
                public_task=dict(slot_b_xy=list(intake.GOAL)),
            ),
        ),
        "unexpected policy field",
    )
    sim = task["simulator_only"]
    for k, v in dict(
        layout_legacy_alias="parallel_two_station",
        required_policy_for_g3="frozen_H1",
        required_testbed="testbed34",
        scene_file="research/r34/scenes/scene_two_station.xml",
        init_grip=0.044,
        extend_hold=False,
        extra_cycles=0,
        disturbance_lines_sha256=sha(("\n".join(intake.SCRIPTS["F7"]) + "\n").encode()),
    ).items():
        require(same(sim[k], v), f"invalid alias or simulator setting {k}")


def _judge(doc):
    require(
        doc["schema_version"] == "r35a_g3_v2_1_judge" and doc["task_slot_id"] == TASK, "judge role"
    )
    expected = doc["expected_judge_assertions"]
    for k, v in dict(
        allocation_class="independent_time_refusal",
        hold_start_step=intake.FORK,
        hold_end_step_exclusive=intake.HOLD_END,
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
    ).items():
        require(same(expected[k], v), f"judge {k}")
    ledger = doc["lossless_reference_events"]
    require(
        ledger["truncated"] is False
        and same(ledger["total_events"], 126)
        and len(ledger["events"]) == 126,
        "event count",
    )
    prior_tick = -1
    epoch = 1
    for i, event in enumerate(ledger["events"]):
        op = event["event"]
        tick = event["plant_event_tick"]
        step = event["plant_event_step"]
        require(
            type(tick) is int
            and prior_tick < tick <= 3137
            and same(step, intake.ORIGIN + 5 * tick)
            and math.isclose(
                float(event["sim_time_s_exact_str"]), step / 500, rel_tol=0, abs_tol=1e-9
            ),
            "event timing",
        )
        require(
            op in {"submit", "grip", "walk", "cancel", "release"}
            and (op == "release") == (i == 125),
            "event type",
        )
        epoch += int(op in {"cancel", "release"})
        require(
            same(event["post_exec_epoch"], epoch)
            and same(event["seq"], i)
            and same(event["request_id"], 1001 + i),
            "event identity",
        )
        require(
            all(
                event[k] == "missing_in_r34_events_csv"
                for k in ("proposed_epoch", "receive_step", "applied_step")
            ),
            "unavailable event evidence",
        )
        require(
            len(event["cmd_vec_exact_str"]) == 3
            and all(
                type(v) is str and math.isfinite(float(v))
                for v in [
                    *event["cmd_vec_exact_str"],
                    event["dur_exact_str"],
                    event["grip_exact_str"],
                ]
            ),
            "event values",
        )
        prior_tick = tick
    require(prior_tick == 3137 and epoch == 5, "terminal event")


def _inspect(root, review):
    """Schema diagnostics alone cannot grant review. Public paths additionally pin every byte."""
    _directory(root)
    hashes = intake.inspect_bundle(root, review)
    _aliases(load(root / "contract.json"), load(root / "inputs.json"))
    _judge(load(root / "judge.json"))
    with (root / "trace_hashes.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f, strict=True))
    required = [list(mapping()["trace_columns"].values())]
    for name, span in intake.SLICES.items():
        required.append([TASK, *map(str, span), "<f8", SEGMENTS[name]])
    require(
        rows == required and hashes == SEGMENTS,
        "unexpected, duplicate, reordered or unmatched slices",
    )
    return hashes


def validate(directory, review):
    """Return only the three judge-side reference digests. The executor must bind both B SHAs."""
    expected = _template(review["a_sha"], review["b_sha"], review["integration_sha"])
    require(same(review, expected), "review mismatch")
    return _inspect(Path(directory), expected)


def make_review(directory, a_sha, b_sha, integration_sha):
    review = _template(a_sha, b_sha, integration_sha)
    validate(directory, review)
    return review


def _extract(root):
    """Materialize only the four known blobs from an existing object database, without fetching."""
    for name, checksum in FILES.items():
        raw = subprocess.check_output(
            ["git", "--no-replace-objects", "cat-file", "blob", f"{A_SHA}:{A_DIRECTORY}/{name}"],
            cwd=intake.ROOT,
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_OPTIONAL_LOCKS": "0"},
        )
        require(sha(raw) == checksum, "wrong Git blob " + name)
        with (root / name).open("xb") as fp:
            fp.write(raw)


def diagnostic(root):
    # The older inspector requires well-formed commit strings for projection tests.
    # Use the known reviewed B baseline for those fields; never publish it as integration.
    baseline = mapping()["based_on_b"]
    review = make_review(root, A_SHA, baseline, baseline)
    events = load(root / "judge.json")["lossless_reference_events"]["events"]
    return dict(
        mode="diagnostic_only",
        launch_allowed=False,
        physical_starts=0,
        a_sha=A_SHA,
        plan_sha=PLAN_SHA,
        files=dict(FILES),
        bundle_sha256=review["bundle_sha256"],
        selectors_sha256=SELECTOR_SHA,
        matrix_sha256=MATRIX_SHA,
        segments=review["segments"],
        reference_events=len(events),
        event_list_sha256=commitment(events),
        simulator_script_sha256=load(root / "inputs.json")["g3_online_tasks"][0]["simulator_only"][
            "disturbance_lines_sha256"
        ],
    )


def main():
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--directory", type=Path)
    source.add_argument("--git", action="store_true")
    parser.add_argument("--b-sha")
    parser.add_argument("--integration-sha")
    args = parser.parse_args()
    if not args.git and not args.directory:
        require(not args.b_sha and not args.integration_sha, "bundle required")
        require(
            digest(PUBLIC) == "00bb6fd1595226f2faf57e9f8afcd6390cc42f1b52ca3754a387b4c8f2cb62cb",
            "baseline import receipt",
        )
        proof = load(PUBLIC)
        mapping()
        require(
            proof["a_sha"] == A_SHA
            and proof["files"] == FILES
            and proof["segments"] == SEGMENTS
            and proof["bundle_sha256"] == commitment(FILES)
            and proof["selectors_sha256"] == SELECTOR_SHA
            and proof["matrix_sha256"] == MATRIX_SHA
            and proof["launch_allowed"] is False
            and proof["physical_starts"] == 0
            and proof["reference_events"] == 126
            and proof["event_list_sha256"]
            == "7584a5a1e6032c37bc966ef02f74d50a10473daf97805bc4a9f98d08bde4b324",
            "public receipt",
        )
        print("G3: pinned diagnostic receipt only. No A bytes re-read and no launch authority.")
        return
    with tempfile.TemporaryDirectory(prefix="g3-input-") as folder:
        root = Path(folder) if args.git else args.directory
        if args.git:
            _extract(root)
        if args.b_sha is not None or args.integration_sha is not None:
            report = make_review(root, A_SHA, args.b_sha, args.integration_sha)
        else:
            report = diagnostic(root)
        print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
