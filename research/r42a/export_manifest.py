"""Export sanitized reports/r42a/manifest.json with SHA-256 digests and zero host path leaks."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from research.r38 import tail

from . import design

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r42a"

# Exact frozen S/C/X code SHA-256s locked at execution SHA 65f13902662e0eab7ded2845a392d870238be043
FROZEN_SCX_SHA256 = {
    "research/r42a/docking_guard.py": "d69d6cd293e531ef57c9bc344915026eb20d32df4ba58983e93592fcf307fe6b",
    "research/r42a/policy.py": "ee1de119a18dcda9045d8a5226a573e144b323cf0cd3ad6eb0ad9539410baa71",
    "research/r42a/design.py": "c376c01e6a78f06238bfabc5ffdf1ba19c258cd0f373a9e335c391f0c06eaa64",
    "research/r42a/runtime.py": "262d35452a16bd60e81bf3bf143254f73d104848991b24b7165ed3eab5e566bd",
    "research/r42a/runner.py": "5d230c6cc10cc6aa16195c5d2402121a487528727fc9fd96715e3f9bfc6018cc",
    "research/r42a/recount.py": "6d138170717df93d5fa6ce97906e7065f540fa29348d3d964830dc951abcfa32",
    "research/r42a/blocks.csv": "7b4ff6fb3dec4f80a727ab741a3a57d289a9d2a41699920d0ff6dc226163fd9a",
}

EXECUTION_LOCKED_SHA = "65f13902662e0eab7ded2845a392d870238be043"
STAGE_S_SEALED_SHA = "f0398aee763f02496555a35b941150b8a048f257"
CI_PRELAUNCH_RUN_ID = "52721161148"

REPORT_FILES = [
    "reports/r42a/REPORT.md",
    "reports/r42a/recount.json",
    "reports/r42a/allocation_status.csv",
    "reports/r42a/g_forensics.json",
    "reports/r42a/stop_80_autopsy.json",
    "reports/r42a/c_discordant_first_diff.json",
    "reports/r42a/dl_offline_analysis.json",
    "reports/r42a/y_cpu_loopback.json",
    "reports/r42a/ledgers/S.csv",
    "reports/r42a/ledgers/C.csv",
    "reports/r42a/figures/fig1_stage_c_paired_and_stop80.png",
    "reports/r42a/figures/fig2_detach_to_exit_timing.png",
    "reports/r42a/figures/fig3_docking_reach_and_nose.png",
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def export_manifest() -> dict:
    # Verify ALL 7 frozen S/C/X files are bit-for-bit unchanged since execution lock!
    frozen_check = {}
    for rel, expected in FROZEN_SCX_SHA256.items():
        actual = _sha256(ROOT / rel)
        if actual != expected:
            raise AssertionError(f"Frozen S/C/X file modified: {rel}: {actual} != {expected}")
        frozen_check[rel] = dict(sha256=actual, bytes=(ROOT / rel).stat().st_size, unchanged=True)

    # Check all report files exist, have LF (for text/csv), and have 0 host path leaks!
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

    stop80 = json.loads((REPORT / "stop_80_autopsy.json").read_text(encoding="utf-8"))
    manifest = dict(
        campaign=design.CAMPAIGN,
        branch="research/r42a-agy",
        main_snapshot=design.MAIN_SNAPSHOT,
        parent_r41b=design.PARENT_R41B,
        execution_locked_sha=EXECUTION_LOCKED_SHA,
        stage_s_sealed_sha=STAGE_S_SEALED_SHA,
        prelaunch_ci_run_id=CI_PRELAUNCH_RUN_ID,
        launch_utc=design.LAUNCH_UTC,
        deadline_utc=design.DEADLINE_UTC,
        blocks_sha256=design.BLOCKS_SHA256,
        frozen_plant_binary_sha256=tail.BINARY_SHA,
        accounting=dict(
            planned_pairs=152,
            planned_cells=304,
            started_cells=96,
            unknown_cells=0,
            unstarted_cells=208,
            stage_s_completed=16,
            stage_c_completed_clean=79,
            stage_c_safety_stop=1,
            stage_c_unstarted=48,
            stage_x_unstarted=80,
            stage_d_unstarted=16,
            stage_l_unstarted=48,
            stage_y_unstarted=16,
            prelaunch_zero_physics_fault_archive="r42a-agy-v1-S-prefault0 (0 physics steps, preserved)",
        ),
        global_stop=stop80["stop_marker"],
        frozen_scx_files=frozen_check,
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
        "MANIFEST_OK:",
        "frozen_unchanged=",
        len(m["frozen_scx_files"]),
        "deliverables=",
        len(m["deliverables"]),
        "host_path_leaks=",
        m["host_path_leaks"],
    )
