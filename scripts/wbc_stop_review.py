"""Retain the sealed native decision. Score pre-exit evidence without a new dispatch."""

from review_sys0 import review
from run_wbc_harness import grade
from wbc_cache import cache_check, stable
from wbc_ledger import ROOT, check, lines, log, need, read, sha, write_json

from rua.evaluation.record import run_dir


def audit():
    check()
    event = next(e for e in log() if e.get("slot") == "R0-08" and e["kind"] == "finish")
    need(event["status"] == "SAFETY_STOP", "seal")
    folder = ROOT / "runs" / event["run"]
    src = ROOT / "slots/R0-08"
    out = run_dir(ROOT, "postmortem")
    print(out)
    logs = (folder / "wbc.log").read_text(errors="replace").splitlines()
    m = read(folder / "metrics.json")
    sig = next(i for i, v in enumerate(logs, 1) if "user interrupted" in v)
    errors = [i for i, v in enumerate(logs, 1) if "[ERROR]" in v]
    request = [i for i, v in enumerate(logs, 1) if "requesting HOLD" in v]
    need(min(errors) > sig and not request, "different native intervention")
    info = read(src / "libraries.json")
    active = {k: dict(exe=d["exe"], libraries=d["libraries"]) for k, d in info.items()}
    need(stable(active) == stable(read(ROOT / "slots/W0-01/active.json")), "static libraries")
    need(
        cache_check(active, folder, src / "codegen") == read(ROOT / "cache-review.json")["output"],
        "code generation",
    )
    write_json(out / "active.json", active)
    for name, h in read(folder / "hashes.json").items():
        need(sha(folder / name) == h, "seal")
    (out / "api").mkdir()
    for file in ("receipts.json", "observation.json"):
        (out / "api" / file).write_bytes((src / "api" / file).read_bytes())
    truth = grade(folder, out / "api")
    derived = out / "review"
    derived.mkdir()
    try:
        review(folder, derived)
    except ValueError as exc:
        need(str(exc) == "R2 gates", "different cause " + str(exc))
    need(not read(derived / "result.json")["unloaded_pass"], "retained")
    data = dict(
        run=folder.name,
        slot="R0-08",
        original=event["status"],
        native=m["status"],
        sigint_line=sig,
        error_lines=errors,
        no_hold_request_in_log=not request,
        chain=m["chain"]["class"],
        strict=m["hold"]["strict"],
        abort=[v for t, k, v in lines(folder / "ros.jsonl") if k == "abort_cause"],
        query_only=truth,
        scope="descriptive information retrieval only; original native group remains sealed",
    )
    write_json(out / "postmortem.json", data)
    print(data)


if __name__ == "__main__":
    audit()
