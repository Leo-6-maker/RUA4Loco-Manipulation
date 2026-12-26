"""Read-only R16 seal verification. Compare the original JSON and CSV wire formats."""

import csv
import io
import json
from pathlib import Path

from r7_common import lines, read, require, sha
from r10_campaign import index
from r16_ledger import ROOT, chains, feedback, gates, trials

SEAL = "1a6d6cfcfbbe14f14bdfca52be130b543cc88a8ff5f9de6ce34b221bcb154c81"


def csv_bytes(rows):
    data = list(rows)
    stream = io.StringIO(newline="")
    fields = list(dict.fromkeys(k for row in data for k in row))
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
    return stream.getvalue().encode("utf8")


def canonical(data):
    return json.dumps(data, sort_keys=True, allow_nan=False)


def verify():
    data = index(ROOT)
    require(data.pop("seal.json") == SEAL and data == read(ROOT / "seal.json"), "sealed files")
    sources = read(ROOT / "build_manifest.json")["sources"]
    require(all(sha(Path(k)) == v for k, v in sources.items()), "build sources")
    for line in (ROOT / "final_sources.txt").read_text().splitlines():
        digest, path = line.split("  ", 1)
        require(sha(Path(path)) == digest, path)
    require(canonical(lines(ROOT / "reference_chain.jsonl")) == canonical(list(chains())), "chain")
    for name, rows in [
        ("trials", trials()),
        ("feedback_matrix", feedback()),
        ("gate_map", gates()),
    ]:
        require((ROOT / (name + ".csv")).read_bytes() == csv_bytes(rows), name)
    print("verified", len(data), SEAL)


if __name__ == "__main__":
    verify()
