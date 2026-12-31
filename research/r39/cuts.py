"""Post-stop first-difference audit. Uses sealed, already selected histories only."""

from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from research.r37 import seal
from research.r37.records import ROOT, check, data, digest, rows, save, sha
from research.r38 import design as older
from research.r38.history import original

from . import design
from .evidence import G, check_archive
from .prefix import compare


def inputs():
    check_archive()
    keys = []
    for x in rows(ROOT / "reports/r37/ledger.csv"):
        if x["started"] == "1" and x["arm"] == "C2":
            keys.append((x["stage"], int(x["order"])))
    for stage in ("38A1", "38A2", "38R1"):
        entries = seal.verify_batch(stage, require_full=False)
        check(
            sha(older.target(stage) / "batch-seal.json")
            == data(older.REPORT / "groups" / stage / "stage.json")["seal"],
            "R38 provenance",
        )
        keys.extend(
            (stage, x["order"]) for x in older.matrix(stage)[: len(entries)] if x["arm"] == "C2"
        )
    keys.extend((G, n) for n in range(1, 6))
    check(len(set(keys)) == len(keys) == 28, "missing prefixes")
    return keys


def sources(key):
    stage, n = key
    if stage in ("D", "V"):
        folder, c, r, _ = original(f"{stage}{n:02}")
    else:
        registry = design if stage == G else older
        c = registry.matrix(stage)[n - 1]
        folder = registry.target(stage) / c["run_id"]
        r = data(folder / "record.json")
    check(
        c["rule"] == "stall"
        and c["scheduler"] == "R1"
        and c["policy"] == "H1"
        and c["arm"] in ("C2", "S0", "S30"),
        "foreign control",
    )
    return folder, c, r


def cut(key):
    folder, c, r = sources(key)
    block = c["block_id"]
    early = compare(c, folder, r, "P11", test_next=block == "NR02")
    fork = early["divergence"]
    tick = early["windows"][0]["tick"] if early["windows"] else early["last"]
    results = {"P11": early}
    for arm in ("P01", "P10", "P00"):
        results[arm] = compare(c, folder, r, arm, through=tick)
    windows = {k: x["windows"] for k, x in results.items()}
    if windows["P11"]:
        check(all(len(z) == 1 for z in windows.values()), "different opportunities")
        for arm in results:
            baseline, own = windows["P11"][0], windows[arm][0]
            check(
                all(
                    baseline[k] == own[k]
                    for k in baseline
                    if k not in ("exception", "allowed", "qualified", "result", "actual_packet")
                ),
                "different visible evidence",
            )
            if arm in ("P01", "P00"):
                check(results[arm]["divergence"] is None, "serial mismatch")
        if windows["P11"][0]["result"] != "SERIAL":
            check(
                fork
                and fork["tick"] == tick
                and fork["actual"]["packet"] == windows["P11"][0]["base_packet"]
                and fork["alternate"]["cid"] is None,
                "no suppressed up",
            )
    else:
        check(all(not z for z in windows.values()), "ambiguous comparison")
    proof = {}
    for arm, result in results.items():
        f = result["divergence"]
        proof[arm] = dict(
            equal=result["decisions"],
            last=result["last"],
            decision=windows[arm][0]["result"] if windows[arm] else None,
            divergence=f["tick"] if f else None,
            new_reason=f["alternate"]["reason"] if f else None,
            fork_hash=digest(f) if f else None,
        )
    return dict(
        stage=key[0],
        order=key[1],
        run_id=c["run_id"],
        block=block,
        template=c["template"],
        delay=c["xr_added_ms"],
        arm=c["arm"],
        source=sha(folder / "record.json"),
        checks=proof,
        overlap=early["windows"][0] if early["windows"] else None,
        prior_to_write=early.get("prewrite_probe"),
        alternate_at42=None,
    )


def main(out):
    keys = inputs()
    dest = Path(out)
    check(not dest.exists(), "use a new destination")
    items = []
    with ProcessPoolExecutor(max_workers=3) as pool:
        for item in pool.map(cut, keys):
            c = item["checks"]["P11"]
            print(
                item["stage"],
                item["order"],
                item["block"],
                c["decision"],
                c["new_reason"],
                flush=True,
            )
            items.append(item)
    check(keys == inputs(), "changed provenance")
    save(dest, items)


if __name__ == "__main__":
    import sys

    main(sys.argv[1])
