"""Accounting, immutable slots and evidence coverage. No private raw inputs required."""

import csv
from collections import Counter
from pathlib import Path

import pytest

REPORT = Path("reports/SYS0_R7")


def table(name):
    with (REPORT / (name + ".csv")).open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_unique_episodes_and_censoring():
    x = table("historical_sequences")
    assert len(x) == len({e["process"] for e in x}) == 3
    assert all(
        r["episode_success"] == "True" and r["research_sequence"] == "UNASSESSABLE" for r in x
    )
    a = table("actions")
    assert Counter(r["episode"] for r in a) == Counter({v["episode"]: 3 for v in x})
    pairs = table("paired_verdicts")
    assert Counter((e["scope"], e["instant_pair"]) for e in pairs) == {
        ("composite", "UNASSESSABLE"): 3,
        ("close", "UNASSESSABLE"): 3,
        ("final_reopen", "NEITHER"): 3,
    }
    for key in {e["episode"] for e in x}:
        items = [r for r in table("shadows") if r["episode"] == key]
        assert len(items) == 9
        assert all(
            r["instant_error"] == "NA" and r["false_success"] == "NA"
            for r in items
            if r["declaration"] == "CENSORED"
        )


def test_evidence_catalogue_linkage():
    c = table("reconciliation")
    assert Counter(r["source"] for r in c) == {"R6_NATIVE": 22, "OLDER_REPLAY": 2, "NO_START": 22}
    assert {r["episode"] for r in table("replay")} == {
        r["run"] for r in c if r["source"] == "R6_NATIVE"
    }
    assert len(table("markers")) == 70
    assert len(table("trials")) == 20
    assert all(x["attempted"] == "0" and x["episode_success"] == "NA" for x in table("trials"))
    assert all(x["complete"] == "False" for x in table("reobservation_pairs"))


def test_same_initial_evidence_no_replay_motion():
    cases = table("cache_development")
    assert len(cases) == 12
    for x, y in zip(cases[::2], cases[1::2], strict=True):
        assert x["arm"] == "A" and y["arm"] == "B"
        for key in ("episode", "cut_s", "initial_row", "prefix", "condition"):
            assert x[key] == y[key]
        assert x["new_dispatch"] == y["new_dispatch"] == "0"
        assert float(y["available_s"]) <= float(y["cut_s"])
        assert int(y["read_count"]) == int(x["condition"] == "stale")


@pytest.mark.parametrize("closed", [False, True])
def test_duplicate_stage_stops_before_allocating(monkeypatch, tmp_path, closed):
    monkeypatch.syspath_prepend("scripts")
    import r7_common

    monkeypatch.setattr(r7_common, "ROOT", tmp_path)
    monkeypatch.setattr(r7_common, "verify", lambda: True)
    monkeypatch.setattr(r7_common, "ledger", lambda: [dict(stage="Z0" if closed else "H01")])
    with pytest.raises(ValueError, match="campaign closed" if closed else "completed stage"):
        r7_common.stage_dir("H01")
    assert not list(tmp_path.iterdir())


def test_reject_unlisted_or_tampered_file(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend("scripts")
    import run_r7

    monkeypatch.setattr(run_r7, "ROOT", tmp_path)
    sample = tmp_path / "test"
    sample.write_text("original")
    (tmp_path / "SHA256SUMS.txt").write_text(run_r7.sha(sample) + "  test\n")
    run_r7.check_files()
    (tmp_path / "unexpected").write_text("added")
    with pytest.raises(ValueError, match="unlisted"):
        run_r7.check_files()
    sample.write_text("changed")
    with pytest.raises(ValueError, match="test"):
        run_r7.check_files()


def test_nested_plan_digest_must_be_included_in_root_seal(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend("scripts")
    import r7_seal
    import run_r7

    monkeypatch.setattr(r7_seal, "ROOT", tmp_path)
    monkeypatch.setattr(run_r7, "ROOT", tmp_path)
    plan = tmp_path / "authority" / "SHA256SUMS.txt"
    plan.parent.mkdir()
    plan.write_text("prior plan digest\n")
    manifest = tmp_path / "SHA256SUMS.txt"
    records = r7_seal.seal_records()
    assert records == [run_r7.sha(plan) + "  authority/SHA256SUMS.txt\n"]
    manifest.write_text("".join(records))
    run_r7.check_files()
    with pytest.raises(ValueError, match="existing root manifest"):
        r7_seal.seal_records()
    plan.write_text("changed")
    with pytest.raises(ValueError, match="authority"):
        run_r7.check_files()


def test_reject_links_before_committing_closure(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend("scripts")
    import r7_seal

    monkeypatch.setattr(r7_seal, "ROOT", tmp_path)
    (tmp_path / "link").symlink_to(tmp_path / "missing")
    with pytest.raises(ValueError, match="link"):
        r7_seal.seal_records()
