"""Check the original J1 evidence. Never regenerate a controller or a raw file."""

from __future__ import annotations

import re
import struct
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .audit_io import (
    BINDING,
    EVIDENCE,
    EXEC,
    LOCK,
    MAIN,
    PILOT,
    check,
    digest,
    encode,
    parse,
    read,
    sha,
    verify_map,
)

BEIJING = timezone(timedelta(hours=8))


def local(at):
    return datetime.fromisoformat(at).astimezone(BEIJING).isoformat(timespec="milliseconds")


def binary_sections(path):
    """Read ELF64 section contents. No loading, writing, patching or execution."""
    raw = path.read_bytes()
    check(raw[:6] == b"\x7fELF\x02\x01", "expected ELF64 LE")
    offset = struct.unpack_from("<Q", raw, 40)[0]
    width, count, names = struct.unpack_from("<HHH", raw, 58)
    headers = [struct.unpack_from("<IIQQQQIIQQ", raw, offset + i * width) for i in range(count)]
    start = headers[names][4]
    result = {}
    dynsize = None
    for ix, kind, flags, addr, off, size, _, _, _, _ in headers:
        if ix == 0:
            continue
        key = raw[start + ix :].partition(b"\0")[0].decode("ascii")
        check(key not in result, "section collision")
        data = raw[off : off + size] if kind != 8 else b""
        if key in (".dynstr", ".dynamic", ".note.gnu.build-id"):
            if key == ".dynstr":
                check(len(data) == size and data.endswith(b"\0"), "bad string table")
                data, n = re.subn(rb"cppadcg_tmp-?[0-9]+\.so(?=\x00)", b"cppadcg_tmp-N.so", data)
                check(n == 1, "unexpected CppAD name")
            elif key == ".dynamic":
                values = list(struct.iter_unpack("<QQ", data))
                check([x for k, x in values if k == 10] == [dynsize], "DT_STRSZ")
                data = b"".join(struct.pack("<QQ", k, x if k != 10 else 0) for k, x in values)
            else:
                check(data[12:16] == b"GNU\0" and len(data) == 36, "build metadata")
                data = data[:16]
        if key == ".dynstr":
            dynsize = size
        # Index by section name. File offsets may shift with string lengths.
        result[key] = (
            kind,
            flags,
            addr if flags & 4 else None,
            sha(data),
            size if kind == 8 else None,
        )
    check(".text" in result and ".dynstr" in result, "no code")
    return result


def check_cache(folder, template, locked):
    files = {
        p.relative_to(folder).as_posix(): digest(p)
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }
    check(files.keys() == locked.keys(), "cache structure")
    libs = []
    for name, h in files.items():
        if name.endswith(".so"):
            expected = binary_sections(template / name)
            actual = binary_sections(folder / name)
            check(actual == expected, f"unexpected compiled section drift: {name}")
            libs.append(
                dict(
                    name=Path(name).name,
                    before=locked[name],
                    after=h,
                    normalized_sections=sha(encode(actual)),
                    text=actual[".text"][3],
                )
            )
        else:
            check(h == locked[name], "generated source drift")
    check(len(libs) == 3, "unexpected generated libraries")
    return libs


def proof(base, root, spent, template):
    evidence = base / "reports/r36_joint/acceptance"
    exec_file = base / "reports/r36_joint/execution_lock.json"
    check(
        digest(exec_file) == LOCK and digest(evidence / "binding.json") == BINDING, "version drift"
    )
    lock = read(exec_file)
    binding = read(evidence / "binding.json")
    check(
        binding["execution_sha"] == EXEC
        and binding["authorization_sha"] == MAIN
        and binding["pilot_sha256"] == PILOT
        and binding["lock_sha256"] == LOCK,
        "wrong authorization",
    )
    pre = read(root / "preflight.json")
    ci = pre["ci"]
    required = dict(M=MAIN, A=binding["a_sha"], B=binding["b_sha"], E=EXEC, Q=EVIDENCE)
    for k, h in required.items():
        y = ci[k]
        check(
            y["head_sha"] == h
            and y["conclusion"] == "success"
            and y["event"] == "push"
            and y["status"] == "completed"
            and y["path"] == ".github/workflows/ci.yml",
            "preflight CI",
        )
    for k, h in binding["evidence"].items():
        check(
            pre["checks"][k] == digest(evidence / (k + ".json")) == h, "changed preflight evidence"
        )
    check(
        pre["checks"]["binding"] == BINDING
        and pre["joint_lock"] == lock["joint_lock"]
        and lock["joint_lock"] == digest(base / "reports/r36_joint/lock.json"),
        "lock mismatch",
    )
    check(
        read(spent)
        == read(root / "authority.json")
        == dict(grant=dict(binding=binding, evidence_sha=EVIDENCE), review_sha=MAIN),
        "marker is not the M/E/Q grant",
    )
    check(pre["proof_bytes"] == spent.stat().st_size <= 4096, "wrong marker size")
    for key, h in lock["private_cache"].items():
        check(
            not Path(key).is_absolute()
            and ".." not in Path(key).parts
            and digest(template / key) == h,
            "private template changed",
        )
    return lock, dict(
        versions=required,
        ci=ci,
        permit=binding["permit_sha256"],
        marker_sha256=digest(spent),
        proof_bytes=spent.stat().st_size,
        spend_local=datetime.fromtimestamp(spent.stat().st_mtime, BEIJING).isoformat(
            timespec="milliseconds"
        ),
        preflight_sha256=digest(root / "preflight.json"),
        preflight_local=local(pre["utc"]),
        resources=pre["resources"],
        binding_sha256=BINDING,
        execution_lock_sha256=LOCK,
        pilot_sha256=PILOT,
        checks=pre["checks"],
    )


def chronology(path, root):
    stamps = [parse(line) for line in path.read_bytes().splitlines()]
    check(
        stamps
        and stamps[0]["stage"] == "preflight"
        and stamps[0]["e"] == EXEC
        and stamps[0]["q"] == EVIDENCE,
        "unbound watch record",
    )
    first = datetime.fromisoformat(stamps[0]["at_utc"])
    prev = 0
    max_drift = 0.0
    orders = {}
    for v in stamps:
        check(v["mono_ns"] > prev, "watch rollback")
        prev = v["mono_ns"]
        now = datetime.fromisoformat(v["at_utc"])
        elapsed = (now - first).total_seconds()
        max_drift = max(max_drift, abs(elapsed - (prev - stamps[0]["mono_ns"]) / 1e9))
        if "order" not in v:
            continue
        i = v["order"]
        row = orders.setdefault(i, {})
        check(i == len(orders) and v["stage"] not in row, "watch order")
        if v["stage"] == "review":
            check(digest(root / f"checked-{i:03}.json") == v["checked"], "watch seal mismatch")
        row[v["stage"]] = v
    check(max_drift < 2, "clock divergence")
    return orders, dict(
        log_sha256=digest(path),
        last_event=stamps[-1]["stage"],
        final_watch_local=local(stamps[-1]["at_utc"]),
        max_abs_drift_s=max_drift,
        begin_count=sum("begin" in v for v in orders.values()),
        spawn_count=sum("spawn" in v for v in orders.values()),
        review_count=sum("review" in v for v in orders.values()),
    )


def verify_cell(folder, cell, lock, monitor):
    root = folder.parent
    ident = cell["run_id"]
    index = cell["order"]
    seal = root / f"checked-{index:03}.json"
    reread = root / f"reread-{index:03}.json"
    data = read(seal)
    check(data["run_id"] == ident == folder.name and not folder.is_symlink(), "swapped folder")
    verify_map(folder, data["files"])
    check(set(data["files"]) == {p.name for p in folder.iterdir() if p.is_file()}, "extra outputs")
    ticket = read(root / f"started-{ident}.json")
    check(
        ticket["matrix"] == digest(root / "assigned.json")
        and ticket["run_id"] == ident
        and ticket["cell"] == sha(encode(cell)),
        "start ticket",
    )
    complete = data["worker_ok"]
    if complete:
        check(
            monitor["review"]["proceed"] and digest(reread) == digest(folder / "physical.json"),
            "host re-read",
        )
    else:
        check(not monitor["review"]["proceed"] and not reread.exists(), "unexpected continuation")
    verify_map(folder, read(folder / "hashes.json"))
    inputs = read(folder / "inputs.json")
    check(
        inputs
        == dict(
            assets=lock["environment"]["frozen"],
            cell=cell,
            execution_sha=EXEC,
            review_sha=MAIN,
            lock_sha256=LOCK,
        )
        and digest(folder / "disturbances.txt") == cell["script_sha256"],
        "frozen inputs",
    )
    dispatch = read(folder / "dispatch.json")
    start = read(folder / "start.json")
    last = read(folder / "caller.json")["ns"] if complete else read(folder / "joining.json")["ns"]
    check(
        start["run_id"] == dispatch["run_id"] == ident
        and dispatch["inputs"] == digest(folder / "inputs.json")
        and monitor["begin"]["mono_ns"]
        <= ticket["start_ns"]
        <= dispatch["ns"]
        <= monitor["spawn"]["mono_ns"]
        <= start["ns"]
        <= read(folder / "termination.json")["sealed_ns"]
        <= last
        <= monitor["sealed"]["mono_ns"]
        <= monitor["review"]["mono_ns"],
        "out-of-order lifecycle",
    )
    return ticket, complete
