"""Verify only the records consumed by the two R10 lines."""

import hashlib
from pathlib import Path

from r10_campaign import (
    GLOBAL,
    HIST,
    OLD,
    R6,
    REPORT,
    SRC,
    authority,
    index_py,
    read,
    require,
    save,
    sha,
    stage,
)


def snapshot():
    authority()
    old = read(OLD / "seal.json")
    refs = [
        "X0/original-stderr.txt",
        "X0/R0-08.json",
        "X1/exit_coverage.csv",
        "X1/gate_decision.json",
        "D2-A/identity.json",
        "M1-f1/contract.json",
        "NEXT.md",
    ]
    for key in refs:
        require(sha(OLD / key) == old[key], key)
    libs = read(OLD / refs[4])["binaries"]
    require(all(sha(Path(k)) == v for k, v in libs.items()), "ROS dependencies")
    expected = {
        n: h
        for h, n in (s.split("  ", 1) for s in (R6 / "SHA256SUMS.txt").read_text().splitlines())
    }
    used = {}

    def verify(p):
        name = str(p.relative_to(R6))
        used[name] = sha(p)
        require(expected[name] == used[name], name)
        return p

    provider = read(verify(R6 / "provider.json"))
    gates = read(verify(next(R6.glob("screen/*/gates.json"))))
    verify(next(R6.glob("screen/*/workspace.json")))
    incident = verify(next(R6.glob("runs/*a995d665/wbc.log")))
    require("Unable to convert call argument '0'" in incident.read_text(), "incident")
    processes = {}
    for i, g in enumerate(gates, 1):
        folder = R6 / f"slots/W0-{i:02}"
        run = g["run"]
        require(read(verify(folder / "native.json"))["run"] == run, run)
        for name in ("refusal", "observation", "path", "receipts"):
            verify(folder / "api" / (name + ".json"))
        run_dir = R6 / "runs" / run
        for name in ("manifest.json", "ros.jsonl", "hand.map"):
            verify(run_dir / name)
        processes[run] = dict(
            loaded=read(verify(run_dir / "loaded.json")),
            libraries=read(verify(folder / "libraries.json")),
        )
    final = read(SRC / "FINAL_RESULT.json")
    source = read(SRC / "SOURCE_FILES.json")
    require(
        source["running_source_sha"] == final["running_source_sha"] == GLOBAL
        and source["source_seal_sha256"] == final["source_seal_sha256"],
        "run pin",
    )
    files = {}
    for marker in sorted(SRC.glob("*.identity")):
        meta = read(marker)
        meta.setdefault("other", None)
        name = marker.stem
        b = (SRC / name).read_bytes()
        require(hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest() == meta["blob"], name)
        require(meta["commit"] == (REPORT if name.endswith(".json") else HIST), name)
        require(meta["other"] in (None, meta["blob"]), name)
        archived = source["source_files"].get(meta["path"])
        h = sha(SRC / name)
        require(archived in (None, h), name)
        files[name] = dict(**meta, sha256=h, listed=archived is not None)
    require(sum(bool(m["other"]) for m in files.values()) == 13, "cross-commit")
    return dict(
        files=files,
        frozen_binaries=final["frozen_binaries"],
        run_manifest=source["source_seal_sha256"],
        original_dynamic_load="UNKNOWN",
        r6=used,
        r9={k: old[k] for k in refs},
        r9_listener=libs,
        recorded_processes=processes,
        provider=provider,
        installed=index_py(),
    )


if __name__ == "__main__":
    data = snapshot()
    with stage("A0") as (out, res):
        save(out / "identity.json", data)
        records = [
            "# R10 版本对照",
            "逐回合源码 " + HIST,
            "全局源码 " + GLOBAL,
            "结果 " + REPORT,
            "| 文件 | 两提交相同 | 运行清单命中 | SHA-256 |",
            "|---|---|---|---|",
        ]
        records.extend(
            f"| {k} | {'是' if m['other'] else '未比较'} | {'是' if m['listed'] else '未列'} | {m['sha256']} |"
            for k, m in data["files"].items()
        )
        records.extend(
            [
                "",
                "历史父环境与进程动态映射未知。仅将清单命中作为同文件证据。R6 四次进程映射和 R9 客户端依赖见 identity.json。本轮未加载控制进程。",
            ]
        )
        save(out / "source_map.md", "\n".join(records) + "\n")
        res.append(
            f"Verified {len(data['files'])} blobs, 13 cross-commit matches, {len(data['r6'])} R6 inputs."
        )
