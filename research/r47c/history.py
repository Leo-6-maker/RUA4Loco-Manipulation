"""Read-only R44 G2 / R45 M. Separate allocation, visible prefix and sealed grade."""

import argparse
import csv
import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from research.r36b.blind import FILES
from research.r37.records import check

from .scoring import seal_raw

ROOT = Path(__file__).resolve().parents[2] / "reports"
PINS = {
    "r44/ledgers/G2.csv": "88227bc952be2d4c12c6afcefb5d412c1270a50698f489e60d95a135c5997515",
    "r45/ledgers/M.csv": "8d087b3a076d1a9f993a6acce003983cfdf8507e8462486cfbf96e2472dff0e6",
    "r44/raw_archive_index.csv": "a004d4ba9e12022aefe94856e1b3bcb0c54a8d2f17c181015d8b949bbe116518",
    "r45/archive_index.json": "8babf2c83c91b56f3150c8f06a2804782e0f094ccae509743564cdc1d25392a5",
}
PREFIX = (
    "feed.bin",
    "gate_evidence.json",
    "inputs.json",
    "record.json",
    "policy.bin",
    "decisions.csv",
)
FOLDERS = {"G2": "r44-agy-v1-G2", "M": "r45-agy-v1-M"}


def pinned(key):
    data = (ROOT / key).read_bytes()
    check(sha256(data).hexdigest() == PINS[key], key)
    return data.decode()


def ledger():
    for key in ("r44/ledgers/G2.csv", "r45/ledgers/M.csv"):
        for r in csv.DictReader(pinned(key).splitlines()):
            if r["arm"] == "V":
                yield r


@dataclass(frozen=True)
class Source:
    run_id: str
    stage: str
    block: str
    delay: int
    phase: int

    def folder(self, root):
        return root / FOLDERS[self.stage] / self.run_id

    @property
    def binding(self):
        return sha256(("R47/historical/V/" + self.run_id).encode()).hexdigest()


def sources():
    pool = {
        r["run_id"]: Source(
            r["run_id"], r["stage"], r["block_id"], int(r["delay_ms"]), int(r["relative_rl_phase"])
        )
        for r in ledger()
    }
    check(len(pool) == len({s.block for s in pool.values()}) == 240, "V denominator")
    check(sum(s.stage == "M" for s in pool.values()) == 96, "M denominator")
    return pool


def anchors():
    g2 = csv.DictReader(pinned("r44/raw_archive_index.csv").splitlines())
    m = json.loads(pinned("r45/archive_index.json"))["stages"]["M"]["runs"]
    return {r["run_id"]: r for r in [*g2, *m] if r["arm"] == "V"}


def sha(file):
    return sha256(file.read_bytes()).hexdigest()


def verify(root, src, index):
    d = src.folder(root)
    hashes = json.loads((d / "hashes.json").read_bytes())
    for f in (*PREFIX, *FILES, "termination.json", "physical.json"):
        check(sha(d / f) == hashes[f], "local hash " + f)
    pin = index[src.run_id]
    for f in ("grade.json", "states.bin", "events.csv", "feed.bin", "record.json", "physical.json"):
        key = f.replace(".", "_") + "_sha256"
        if key in pin:
            check(sha(d / f) == pin[key], "published hash " + f)
    cell = json.loads((d / "inputs.json").read_bytes())["cell"]
    check(
        cell["arm"] == "V"
        and cell["run_id"] == src.run_id
        and cell["stage"] == src.stage
        and cell["block_id"] == src.block
        and cell["delay_ms"] == src.delay
        and cell["relative_rl_phase"] == src.phase,
        "identity",
    )
    return cell, {f: hashes[f] for f in FILES}


def offline(root, out):
    """No selector, no label join. Seal every source in an independent scratch area."""
    root = root.resolve(strict=True)
    check(not out.resolve().is_relative_to(root), "do not write into archives")
    out.mkdir(parents=True, exist_ok=False)
    index = anchors()
    seals = {}
    for src in sources().values():
        d = src.folder(root)
        cell, hashes = verify(root, src, index)
        code = json.loads((d / "termination.json").read_bytes())["exit_code"]
        seals[src.binding] = seal_raw(
            d,
            out / f"{src.binding}.json",
            template=cell["template"],
            origin_step=cell["origin_step"],
            exit_code=code,
            evidence_kind="historical",
            binding=src.binding,
            sources=hashes,
        )
    (out / "index.json").write_text(json.dumps(seals, sort_keys=True))
    print("sealed", len(seals), sha(out / "index.json"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    offline(args.root, args.out)
