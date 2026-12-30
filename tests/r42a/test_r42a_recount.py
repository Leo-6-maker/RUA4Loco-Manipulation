"""Zero-physics offline regression tests for R42-A closeout deliverables, recount, and hashes."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from research.r34 import common34
from research.r35b import payload as r35b_payload
from research.r35b import xr as r35b_xr
from research.r42a import export_manifest, recount
from rua.backends import admission, system0

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r42a"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def test_frozen_scx_files_unchanged_after_first_physics():
    for rel, expected in export_manifest.FROZEN_SCX_SHA256.items():
        actual = _sha256(ROOT / rel)
        assert actual == expected, f"Frozen S/C/X file drifted after launch: {rel}"


def test_recount_matches_committed_json_exactly():
    committed = json.loads((REPORT / "recount.json").read_text(encoding="utf-8"))
    fresh = recount.recount_available()
    assert fresh == committed
    assert fresh["stage_s"]["gate"]["passed"] is True
    assert fresh["stage_s"]["n_cells"] == 16
    assert fresh["stage_c"]["n_cells"] == 80
    assert fresh["stage_c"]["complete_pairs"] == 40
    assert fresh["stage_c"]["safety_stops"] == 1
    assert fresh["stage_c"]["integrity_faults"] == 0
    assert fresh["stage_c"]["false_public"] == 0
    assert fresh["stage_c"]["at42"]["control"] == 12
    assert fresh["stage_c"]["at42"]["candidate"] == 26
    assert fresh["stage_c"]["at42"]["wins"] == 22
    assert fresh["stage_c"]["at42"]["losses"] == 8
    assert fresh["stage_c"]["J"]["control"] == 0
    assert fresh["stage_c"]["J"]["candidate"] == 12
    assert fresh["stage_c"]["at42_bounds"]["bounds_pairs"] == [-10, 38]
    assert fresh["stage_c"]["J_bounds"]["bounds_pairs"] == [-12, 36]


def test_allocation_status_covers_all_304_cells_with_lf():
    p = REPORT / "allocation_status.csv"
    raw = p.read_bytes()
    assert b"\r\n" not in raw, "allocation_status.csv must use LF line endings"
    with p.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 304
    completed = [r for r in rows if r["status"] == "completed"]
    stopped = [r for r in rows if r["status"] == "safety_stop"]
    unstarted = [r for r in rows if r["status"] == "unstarted_after_global_stop"]
    assert len(completed) == 95
    assert len(stopped) == 1
    assert len(unstarted) == 208
    assert stopped[0]["stage"] == "C"
    assert stopped[0]["block_id"] == "R42A_C40"
    assert stopped[0]["arm"] == "V"
    assert int(stopped[0]["order"]) == 80


def test_manifest_digests_and_zero_host_path_leaks():
    manifest = json.loads((REPORT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["host_path_leaks"] == 0
    assert manifest["accounting"]["started_cells"] == 96
    assert manifest["accounting"]["unknown_cells"] == 0
    assert manifest["accounting"]["unstarted_cells"] == 208
    for rel, meta in manifest["deliverables"].items():
        p = ROOT / rel
        assert p.is_file(), f"Missing deliverable: {rel}"
        raw = p.read_bytes()
        assert len(raw) == meta["bytes"], f"Byte mismatch: {rel}"
        assert _sha256(p) == meta["sha256"], f"SHA-256 mismatch: {rel}"
        if p.suffix in (".md", ".json", ".csv"):
            txt = raw.decode("utf-8")
            if p.suffix == ".csv":
                assert "\r\n" not in txt, f"CRLF in {rel}"
            for bad in ("/home/leon", "C:\\Users", "C:/Users"):
                assert bad not in txt, f"Host path leak ({bad}) in {rel}"


def test_section71_pure_cpu_dyaw_wire_and_observability_gap():
    """CI-safe pure-Python verification of Section 7.1 dyaw_rad encoding & payload.py gap."""
    feed = [0.0] * 52
    feed[0], feed[1], feed[2], feed[4], feed[5] = 100.0, 1.0, 0.99, 2.0, 1.0
    feed[14], feed[28], feed[43], feed[45], feed[51] = 1.0, 15.0, 0.005, 60.0, 1.0
    shas = set()
    for cid, dyaw in ((101, +0.05), (102, -0.05), (103, 0.0)):
        pkt = common34.move_pkt(cid, 1, np.zeros(3), 0.8, 777, dyaw_rad=dyaw)
        admission.before_write(tuple(feed), pkt, scheduler="R1", prior=None, async_rt=True)
        raw = system0.COMMAND.pack(*pkt[:8], 777, *pkt[9:])
        req = r35b_xr._request(raw)
        redacted = system0.COMMAND.unpack(bytes.fromhex(req["payload"]))
        assert redacted[8] == 0.0
        assert math.isclose(redacted[9], dyaw, abs_tol=0.0)
        shas.add(req["payload_sha256"])
        # Confirm observability gap: events.csv omits r0, so payload.agrees ignores dyaw_rad!
        ev = dict(id=str(cid), event="submit", dx="0.0", dy="0.0", dz="0.0", dur="0.8", grip="0.0")
        assert r35b_payload.agrees(pkt, ev) is True
    assert len(shas) == 3
