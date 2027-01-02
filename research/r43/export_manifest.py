"""Export sanitized reports/r43/manifest.json with SHA-256 digests and zero host path leaks."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from research.r38 import tail

from . import design

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r43"

# Frozen R43 execution modules locked prior to S2/M/C execution (at commit 8e3a06e9...)
LOCKED_EXECUTION_SHA256 = {
    "research/r43/design.py": "1c671fb900f1e723bf46bbd4f68f7de23a83a3cb06789eb528d7b7137bef55b3",
    "research/r43/policy.py": "550fe75b81fe368ff4196566dee026cdc75bc83d2ae96710385090ac3778d927",
    "research/r43/runtime.py": "b966e35cd4d187601196c60e9b29c3b919c300040959907f76a80425d35ff793",
    "research/r43/runner.py": "5dd713e66aeff006ba31f199c63c2372b5b47e9d1a78672de8b6c318b908559b",
    "research/r43/yaw_probe.py": "a08688f7e24c3f3b8aa2268951019eead7dc61a39264030d4ae4528adac464b4",
    "research/r43/recount.py": "3282edb9ec0eeb11a9e95379f58136437a0e272070e68ab4a7031641d4e2c7b3",
    "research/r43/audit_r42b_byaw.py": "590518e40220a52539f8f10e01438af83bdf8ae52ec2f1bab9c45f65af385cec",
    "research/r43/blocks.csv": "9cea049483bc509f5dbd16fb9a72a7db44bb5e1d194162f309c88be44c379092",
}

COMMIT_TIMELINE = dict(
    parent_r42b_sha="eb25847087f2aab0605122f2fde1594cc2ae4601",
    initial_r43_lock_sha="4b1a85425ef1fc86b98ba9f50a8c0c1043707cb9",
    yaw_credential_fix_sha="535613c4ee99ab8dfb1e072938115f933d38cbbf",
    yaw_rescore_fix_sha="33838bd52e4355ffb954fb645bff85003842fb6f",
    stage_y_sealed_sha="0b0ba31f09f69a2e6414e76998d104559005034f",
    stage_sv1_and_r2_pivot_sha="8e3a06e9cebd7e0f696b88a6dacae665285a1b0f",
    stage_s2_sealed_sha="6a610ec696c27fb5667a7bbe320055e0a8ed7a03",
    stage_m_sealed_sha="f264e6edaced3a90ecd7ded233f4d5e97f6fd24e",
    stage_c_sealed_sha="afbfc2680d07b9b2b4050fdbc7a8958503dd4303",
    origin_main_handoff_sha="c7c431bb9d079955a9359122d8ea334ea92f6b14",
)

REPORT_FILES = [
    "reports/r43/REPORT.md",
    "reports/r43/STATUS.md",
    "reports/r43/recount.json",
    "reports/r43/allocation_status.csv",
    "reports/r43/allocation_diff_map.csv",
    "reports/r43/raw_archive_index.csv",
    "reports/r43/errata_r43_audit.json",
    "reports/r43/byaw_r42b_audit.json",
    "reports/r43/sec4_byaw_and_yaw_audit.json",
    "reports/r43/s_v1_finger_caging_autopsy.json",
    "reports/r43/y_all_details.json",
    "reports/r43/c_and_m_deep_analysis.json",
    "reports/r43/safety_ab_all240.json",
    "reports/r43/rua_llm_handoff_check.json",
    "reports/r43/ledgers/Y.csv",
    "reports/r43/ledgers/S_v1.csv",
    "reports/r43/ledgers/S2.csv",
    "reports/r43/ledgers/M.csv",
    "reports/r43/ledgers/C.csv",
    "reports/r43/figures/fig1_r43_stage_c_and_m_funnel.png",
    "reports/r43/figures/fig2_finger_caging_and_retract_timing.png",
    "reports/r43/figures/fig3_stage_y_yaw_and_safety.png",
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def export_manifest() -> dict:
    locked_check = {}
    for rel, expected in LOCKED_EXECUTION_SHA256.items():
        actual = _sha256(ROOT / rel)
        if actual != expected:
            raise AssertionError(f"Locked R43 file drifted: {rel}: {actual} != {expected}")
        locked_check[rel] = dict(sha256=actual, bytes=(ROOT / rel).stat().st_size, unchanged=True)

    host_leaks = 0
    files_meta = {}
    for rel in REPORT_FILES:
        p = ROOT / rel
        if not p.is_file():
            raise FileNotFoundError(f"Missing report deliverable: {rel}")
        raw = p.read_bytes()
        if p.suffix in (".md", ".json", ".csv"):
            txt = raw.decode("utf-8")
            if p.suffix == ".csv" and "\r\n" in txt:
                raise AssertionError(f"CRLF detected in CSV: {rel}")
            for bad in ("/home/leon", "C:\\Users", "C:/Users"):
                if bad in txt:
                    host_leaks += 1
                    raise AssertionError(f"Host path leak ({bad}) in {rel}")
        files_meta[rel] = dict(sha256=_sha256(p), bytes=len(raw))

    manifest = dict(
        campaign=design.CAMPAIGN,
        branch="research/r43-agy",
        user_grant_note=design.USER_GRANT_NOTE,
        launch_utc=design.LAUNCH_UTC,
        deadline_utc=design.DEADLINE_UTC,
        no_new_cell_cutoff_utc=design.NO_NEW_CELL_CUTOFF_UTC,
        original_blocks_4b1a854_sha256=(
            "494ac548af8f7b77d915ff972bfd9fcd086047e59fe883b5e8f65a45f65a507a"
        ),
        active_blocks_8e3a06e_sha256=design.BLOCKS_SHA256,
        frozen_plant_binary_sha256=tail.BINARY_SHA,
        commit_timeline=COMMIT_TIMELINE,
        accounting=dict(
            hard_cap_cells_r43_agy_12h=264,
            allocated_cells_in_current_blocks_csv=280,
            started_completed_clean_cells=240,
            prefault0_attempts=1,
            prefault0_detail=(
                "r43-agy-v1-Y-prefault0 (R43_Y01 Y1 under 4b1a8542: 5,888 MuJoCo settle steps / "
                "11.776 s sim / 7.251 s wall, 0 accepted commands; preserved untouched)"
            ),
            total_physical_starts_including_prefault0=241,
            safety_stops=0,
            integrity_faults=0,
            false_public_claims=0,
            unknown_cells=0,
            unstarted_cells=40,
            unstarted_stage="X (40 cells, intentionally not started to respect 264-cell cap)",
            stage_y_completed=16,
            stage_sv1_completed=16,
            stage_s2_completed=16,
            stage_m_completed=64,
            stage_c_completed=128,
            stage_x_started=0,
            executed_matched_initial_494ac548_identity=128,
            executed_changed_or_added_under_9cea0494=112,
            global_stop_triggered=False,
        ),
        locked_execution_files=locked_check,
        deliverables=files_meta,
        host_path_leaks=host_leaks,
    )
    txt = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    for bad in ("/home/leon", "C:\\Users", "C:/Users"):
        assert bad not in txt, f"Host path leak ({bad}) in manifest.json"
    (REPORT / "manifest.json").write_text(txt, encoding="utf-8", newline="\n")
    return manifest


if __name__ == "__main__":
    m = export_manifest()
    print(
        "R43_MANIFEST_OK:",
        "locked=",
        len(m["locked_execution_files"]),
        "deliverables=",
        len(m["deliverables"]),
        "host_path_leaks=",
        m["host_path_leaks"],
    )
