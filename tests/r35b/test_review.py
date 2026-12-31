"""Keep the public review package independently checkable offline."""

import csv
import hashlib
import json
import runpy
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "reports/r35b"
VERIFY = runpy.run_path(str(ROOT / "research/r35b/verify_public.py"))["verify"]
RECOUNT = runpy.run_path(str(ROOT / "research/r35b/recount.py"))["recount"]


def test_frozen_ledger_inventory():
    VERIFY(PUBLIC)
    summary = RECOUNT(PUBLIC, full=True)
    assert summary == json.loads((PUBLIC / "recount.json").read_text())
    assert {name: result["assigned"] for name, result in summary["groups"].items()} == dict(
        delivery=10, refusal=3, revoke=2
    )


def test_window_recheck_independent_of_summary_hash(tmp_path):
    folder = tmp_path / "copy"
    shutil.copytree(PUBLIC, folder)
    window = folder / "windows.csv"
    with window.open() as src:
        rows = list(csv.DictReader(src))
    rows[0]["speed_mm_s"] = "15"
    with window.open("w", newline="") as output:
        w = csv.DictWriter(output, fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)
    manifest = folder / "manifest.json"
    seals = json.loads(manifest.read_text())
    seals["summaries"][window.name] = hashlib.sha256(window.read_bytes()).hexdigest()
    manifest.write_text(json.dumps(seals))
    with pytest.raises(ValueError, match="speed_mm_s"):
        VERIFY(folder)
