"""Offline supplement inventory + independent joins, Python standard library.

The G4 manifest is immutable. Compare its complete inventory outside this new
directory, then check all the added bytes as a separate set. No network, Git
mutation, authorization, execution or dynamics are available here.
"""

import argparse
import csv
import re
import xml.etree.ElementTree as ET
from collections import Counter

from research.r37 import archive
from research.r37.records import J1, REPORT, ROOT, check, data, digest, rows, save, sha

AREA = REPORT / "supplement"
MANIFEST = AREA / "manifest.json"
BASE = "61cbcd58611b7e6d06c4a7ce7261194429934752"
G4 = "03d1f4225f23ab8289009cf266221e05bbf6789eb2ba6ca7e63ffea8b067c64e"
STOP = "6eddd15fa7536783f66349e84b2c0fb523294225756f1a531a2bb1c7ee6e3a0b"
REVIEW = "ba4b4d7e6c6867e8d3558e132ee2e0ba40627b51"


def frozen():
    check(sha(archive.MANIFEST) == G4, "different G4 inventory")
    expected = data(archive.MANIFEST)
    outside = {k: v for k, v in archive.inventory().items() if AREA not in (ROOT / k).parents}
    check(outside == expected["files"] and len(outside) == 229, "G4 membership or bytes")
    dv = [archive.audit(s) for s in ("D", "V")]
    check(
        dv == expected["stages"]
        and dv[0]["returned"] < data(REPORT / "V/stage.json")["consumed_utc"],
        "receipts",
    )
    check(data(REPORT / "V/stage.json")["stop"] == STOP, "missing stop")
    for group, n, starts, pass_count, neg_count in (("D", 32, 32, 20, 0), ("V", 96, 17, 12, 1)):
        items = rows(REPORT / group / "ledger.csv")
        check(
            len(items) == n
            and [i["dispatched"] == "1" for i in items] == [j < starts for j in range(n)],
            "assignment changed",
        )
        check(
            Counter(i["at42"] for i in items)
            == Counter({"1": pass_count, "0": neg_count, "NA": n - pass_count - neg_count}),
            "not an offline supplement",
        )
    return {entry["stage"]: entry["spent"] for entry in dv}


def identity(table):
    index = {r["name"]: r["input_sha256"] for r in table}
    check(len(table) == len(index) == 167, "duplicate or missing task")
    return index


def sources():
    public = {}
    for key in ("D", "V", "J1"):
        tab = rows((J1 if key == "J1" else REPORT / key) / "raw_index.csv")
        public[key] = {
            r.get("key", r.get("path")): r.get("file_sha256", r.get("sha256")) for r in tab
        }
        check(len(public[key]) == len(tab), "key collision")
    population = rows(AREA / "sense/population.csv")
    pins = identity(population)
    check(
        pins == identity(rows(AREA / "contact/population.csv")),
        "changed archives between S2 and S3",
    )
    ids = {r["name"]: r["group"] for r in population}
    check(Counter(ids.values()) == dict(D=32, V=17, J1=22, R34=96), "group coverage")
    components = {}
    for r in rows(AREA / "grip/inputs.csv"):
        key = r["name"]
        check(key not in components and ids[key] in public, "S1 coverage")
        inputs = {k: v for k, v in r.items() if k not in {"name", "run"} and v != "NA"}
        for k, h in inputs.items():
            check(public[ids[key]][r["run"] + "/" + k] == h, "S1 input pin")
        components[key] = inputs
    historical = data(REPORT / "historical/inputs.json")
    for name, group in ids.items():
        if group == "R34":
            components[name] = {
                file: historical[name + "/" + file]
                for file in (
                    "states.bin",
                    "markers.csv",
                    "ticks.bin",
                    "events.csv",
                    "targets.csv",
                    "agent_report.json",
                    "scenario.json",
                )
            }
    check({n: digest(x) for n, x in components.items()} == pins, "per-task source mismatch")
    terminal = rows(AREA / "alignment/terminal.csv")
    check(
        len(terminal) == 71
        and {r["name"] for r in terminal} == {k for k, v in ids.items() if v != "R34"},
        "terminal subset",
    )
    counts = Counter(
        {g: sum(len(components[n]) for n in ids if ids[n] == g) for g in set(ids.values())}
    )
    hashes = [v for c in components.values() for v in c.values()]
    check(
        len(hashes) == 1458 and all(re.fullmatch("[0-9a-f]{64}", v) for v in hashes), "input totals"
    )
    return dict(
        tasks=len(ids),
        by_group=dict(counts),
        items=len(hashes),
        unique_sha256=len(set(hashes)),
        map_sha256=digest(pins),
    )


def measure(path):
    check(path.resolve() == path, "linked entry")
    info = dict(bytes=path.stat().st_size, sha256=sha(path))
    if path.suffix == ".csv":
        with path.open(encoding="utf-8", newline="") as f:
            stream = csv.reader(f, strict=True)
            header = next(stream)
            check(len(set(header)) == len(header) and all(header), "invalid header")
            n = 0
            for row in stream:
                check(len(row) == len(header), "row length " + path.name)
                n += 1
            info.update(rows=n, columns=len(header))
    elif path.suffix == ".md":
        for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf8")):
            if link.startswith("https://"):
                continue
            p = (path.parent / link.split("#")[0]).resolve()
            check(ROOT in p.parents and p.is_file(), "broken local link " + link)
    elif path.suffix == ".svg":
        svg = ET.parse(path).getroot()
        check(
            svg.tag == "{http://www.w3.org/2000/svg}svg"
            and all(
                e.tag.split("}")[-1] not in ("script", "image", "foreignObject") for e in svg.iter()
            ),
            "invalid plot",
        )
    elif path.suffix == ".json":
        data(path)
    else:
        check(path.suffix == ".py", "unexpected file type")
    return info


def collect():
    spent = frozen()
    source = sources()
    files = {}
    for path in sorted(AREA.rglob("*")):
        check(not path.is_symlink(), "linked supplement path")
        if (
            path == MANIFEST
            or path.is_dir()
            or ("__pycache__" in path.parts and path.suffix == ".pyc")
        ):
            continue
        files[path.relative_to(AREA).as_posix()] = measure(path)
    extra = [J1 / n for n in ("raw_index.csv", "disturbances.csv", "ledger.csv")]
    extra += [
        ROOT / n
        for n in (
            "research/r36b/vision.py",
            "research/r36_j1_results/review/geometry.py",
            "research/r34/testbed/plant34.cpp",
            "research/r34/scenes/scene_two_station.xml",
            "research/r34/policies34.py",
        )
    ]
    return dict(
        scope="POST_HOC_OFFLINE_ONLY",
        base=BASE,
        original_manifest_sha256=G4,
        review=REVIEW,
        stop_sha256=STOP,
        spent=spent,
        inputs=source,
        external={p.relative_to(ROOT).as_posix(): sha(p) for p in extra},
        files=files,
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--create", action="store_true", help="only when sealing a new inventory, never replaces"
    )
    new = ap.parse_args().create
    ref = collect()
    if new:
        save(MANIFEST, ref)
    check(ref == data(MANIFEST), "unexpected supplement bytes, names or source bindings")
    print("G4 229 unchanged, STOP verified, offline follow-up", len(ref["files"]), "files")
    print(ref["inputs"])
    print("Supplement manifest SHA-256", sha(MANIFEST))


if __name__ == "__main__":
    main()
