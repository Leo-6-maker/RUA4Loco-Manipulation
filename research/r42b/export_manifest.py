"""Export sanitized reports/r42b/manifest.json with SHA-256 digests and zero host path leaks."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from research.r38 import tail

from . import design

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r42b"

# Exact frozen S/C/X code SHA-256s locked at execution SHA 7d3685e3fa8f28717c191ea776dc991bb846c4cf
FROZEN_SCX_SHA256 = {
    "research/r42b/docking_guard.py": "c0ec7ef21546966d35787527e2023744200bf05f4e8a9a0c29a9667ab9104c01",
    "research/r42b/policy.py": "1f33a245bddccbb9f4cff28471000e6020b2cf8e41e8573b6489bb940f7dda56",
    "research/r42b/design.py": "7bad3920330b54daa6e51b65cc7698ba6ad0a0fffd16a3b508cfd6522fa0a1c7",
    "research/r42b/runtime.py": "7a10b715fe9a4c810c7828d709963a47899e70031d7bbb8f62fc7697b0c8b795",
    "research/r42b/runner.py": "a93d4821adc7c7c9a052dba590746737091e6a2158de204d937130286aabf644",
    "research/r42b/recount.py": "75079cab10aa5df63e9bd27ace9f12fb56eb254c9077729cd103bc2a819cd2cc",
    "research/r42b/blocks.csv": "e898bc39bcbb635bd68cf025faddf3881ffa0c69a632527cad225599355347f7",
}

# Isolated Stage D/L and Stage Y modules locked at 59cbbb6c2372a82f121717d59c70ef2ea05807f4
LOCKED_DLY_SHA256 = {
    "research/r42b/lift_w.py": "a8bda63746db3812f0cc94419d97a32e8f0779113826926a2151619313d3e5f1",
    "research/r42b/yaw_probe.py": "7c44c4085b6455b94f0739fb9f918cc7cd3fd10c3ba8aa632875a80d9ae8313e",
}

SCX_EXECUTION_LOCKED_SHA = "7d3685e3fa8f28717c191ea776dc991bb846c4cf"
STAGE_S_SEALED_SHA = "69b5f212ca07e0c7535fe132fcd1531cf53a8ef8"
STAGE_C_SEALED_SHA = "961986879ffddca1eedb8da20e021292f8410989"
STAGE_X_SEALED_SHA = "57b9800ef9b31d87a332fd8cb1a2f082a7eecb59"
DLY_LOCKED_SHA = "59cbbb6c2372a82f121717d59c70ef2ea05807f4"
STAGE_D_SEALED_SHA = "28ae23ceb02ce0ccbb43fa72387e6c0ca48400d3"
CI_SCX_PRELAUNCH_RUN_ID = "52740273381"
CI_STAGE_C_RUN_ID = "52760405198"
CI_STAGE_X_RUN_ID = "52772310491"
CI_DLY_LOCKED_RUN_ID = "52772775951"

REPORT_FILES = [
    "reports/r42b/REPORT.md",
    "reports/r42b/recount.json",
    "reports/r42b/allocation_status.csv",
    "reports/r42b/c_full_64pair_analysis.json",
    "reports/r42b/x_transfer_analysis.json",
    "reports/r42b/dl_and_stop251_analysis.json",
    "reports/r42b/safety_ab_all251.json",
    "reports/r42b/ledgers/S.csv",
    "reports/r42b/ledgers/C.csv",
    "reports/r42b/ledgers/X.csv",
    "reports/r42b/ledgers/D.csv",
    "reports/r42b/ledgers/L.csv",
    "reports/r42b/figures/fig1_confirmatory_c_and_x.png",
    "reports/r42b/figures/fig2_detach_to_exit_and_dl.png",
    "reports/r42b/figures/fig3_ab_docking_251_zero_stops.png",
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def export_manifest() -> dict:
    # Verify ALL 7 frozen S/C/X files + 2 locked D/L/Y files are bit-for-bit unchanged!
    frozen_scx_check = {}
    for rel, expected in FROZEN_SCX_SHA256.items():
        actual = _sha256(ROOT / rel)
        if actual != expected:
            raise AssertionError(f"Frozen S/C/X file modified: {rel}: {actual} != {expected}")
        frozen_scx_check[rel] = dict(
            sha256=actual, bytes=(ROOT / rel).stat().st_size, unchanged=True
        )

    locked_dly_check = {}
    for rel, expected in LOCKED_DLY_SHA256.items():
        actual = _sha256(ROOT / rel)
        if actual != expected:
            raise AssertionError(f"Locked D/L/Y file modified: {rel}: {actual} != {expected}")
        locked_dly_check[rel] = dict(
            sha256=actual, bytes=(ROOT / rel).stat().st_size, unchanged=True
        )

    # Check all report files exist, have LF (for CSVs), and have 0 host path leaks!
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

    dl = json.loads((REPORT / "dl_and_stop251_analysis.json").read_text(encoding="utf-8"))
    manifest = dict(
        campaign=design.CAMPAIGN,
        branch="research/r42b-agy",
        user_grant_note=design.USER_GRANT_NOTE,
        main_snapshot=design.MAIN_SNAPSHOT,
        parent_r42a=design.PARENT_R42A,
        scx_execution_locked_sha=SCX_EXECUTION_LOCKED_SHA,
        stage_s_sealed_sha=STAGE_S_SEALED_SHA,
        stage_c_sealed_sha=STAGE_C_SEALED_SHA,
        stage_x_sealed_sha=STAGE_X_SEALED_SHA,
        dly_locked_sha=DLY_LOCKED_SHA,
        stage_d_sealed_sha=STAGE_D_SEALED_SHA,
        ci_runs=dict(
            scx_prelaunch=CI_SCX_PRELAUNCH_RUN_ID,
            stage_c_sealed=CI_STAGE_C_RUN_ID,
            stage_x_sealed=CI_STAGE_X_RUN_ID,
            dly_locked=CI_DLY_LOCKED_RUN_ID,
        ),
        launch_utc=design.LAUNCH_UTC,
        deadline_utc=design.DEADLINE_UTC,
        blocks_sha256=design.BLOCKS_SHA256,
        frozen_plant_binary_sha256=tail.BINARY_SHA,
        accounting=dict(
            planned_pairs=152,
            planned_cells=304,
            started_cells=251,
            completed_clean_cells=250,
            safety_stops=0,
            integrity_fault_cells=1,
            unknown_acceptance_cells=1,
            unstarted_cells=53,
            stage_s_completed=16,
            stage_c_completed=128,
            stage_x_completed=80,
            stage_d_completed=16,
            stage_l_completed_clean=10,
            stage_l_integrity_fault_stop=1,
            stage_l_unstarted=37,
            stage_y_unstarted=16,
            prelaunch_zero_physics_fault_archive=(
                "r42b-agy-v1-S-prefault0 (0 files, 0 physics steps, OpenBLAS thread check; preserved)"
            ),
        ),
        global_stop=dl["stop_251_autopsy"]["stop_marker"],
        frozen_scx_files=frozen_scx_check,
        locked_dly_files=locked_dly_check,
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
        "frozen_scx=",
        len(m["frozen_scx_files"]),
        "locked_dly=",
        len(m["locked_dly_files"]),
        "deliverables=",
        len(m["deliverables"]),
        "host_path_leaks=",
        m["host_path_leaks"],
    )
