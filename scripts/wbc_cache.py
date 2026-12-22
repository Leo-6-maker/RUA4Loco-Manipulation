"""Verify auto-generated cache outputs without editing or loading any shared object."""

import hashlib
import re
import struct
from pathlib import Path

from check_e005 import need, sha


def identity(buf):
    # Include machine code, constants, symbols, relocations and the generated program.
    # Only a GNU build ID and CppAD's unique DT_SONAME number vary across launches.
    need(buf[:6] == b"\x7fELF\x02\x01", "ELF64")
    off = struct.unpack_from("<Q", buf, 40)[0]
    step, n, s = struct.unpack_from("<HHH", buf, 58)
    need(step == 64, "header")
    rows = [struct.unpack_from("<IIQQQQIIQQ", buf, off + i * step) for i in range(n)]

    def payload(row):
        return buf[row[4] : row[4] + row[5]]

    names = payload(rows[s])
    sections = {names[r[0] :].split(b"\0")[0].decode(): r for r in rows}
    dyn = sections[".dynamic"]
    entries = list(struct.iter_unpack("<QQ", payload(dyn)))
    loc = next(v for tag, v in entries if tag == 14)
    strings = sections[".dynstr"]
    soname = payload(strings)[loc:].split(b"\0")[0]
    need(
        re.fullmatch(
            rb"dynamics_(?:flow_map|guard_surfaces|jump_map)_libcppadcg_tmp-?[0-9]+\.so", soname
        ),
        "temporary name",
    )
    keep = hashlib.sha256()
    keep.update(buf[:64])
    for name, row in sections.items():
        data = payload(row)
        if name == ".note.gnu.build-id":
            need(len(data) == 36 and data[12:16] == b"GNU\x00", "build ID")
            data = data[:16]
        if name == ".dynamic":
            data = b"".join(struct.pack("<QQ", k, v if k not in (7, 10) else 0) for k, v in entries)
            need((10, strings[5]) in entries, "strsz")
            need((7, sections[".rela.dyn"][3]) in entries, "relocation address")
        if name == ".rela.dyn":
            need(row[3] == row[4] == (strings[3] + strings[5] + 7) // 8 * 8, "section alignment")
            row = (*row[:3], 0, *row[4:])
        if name == ".dynstr":
            data = data.replace(soname, soname.split(b"tmp")[0] + b"tmpN.so")
        # .dynstr length and aligned offsets can depend on the temporary suffix length.
        keep.update(str((name, row[1:4], row[6:], len(data))).encode() + data)
    return keep.hexdigest()


def collect(directory):
    files = [p for p in directory.rglob("*") if p.is_file() and p.suffix in (".c", ".so")]
    need(sum(p.suffix == ".so" for p in files) == 3 and len(files) == 30, "three codegen products")
    return {
        str(p.relative_to(directory)): (sha(p) if p.suffix == ".c" else identity(p.read_bytes()))
        for p in files
    }


def stable(active):
    return {
        k: dict(
            exe=v["exe"],
            libraries={p: h for p, h in v["libraries"].items() if "/cppad_generated/" not in p},
        )
        for k, v in active.items()
    }


def cache_check(active, folder, cache):
    for name in ("mobile_manipulator_mpc_node", "go2_x5_ocs2_node"):
        paths = {p: h for p, h in active[name]["libraries"].items() if "/cppad_generated/" in p}
        need(
            len(paths) == 3
            and all(
                Path(p).is_relative_to(cache.resolve()) and sha(Path(p)) == h
                for p, h in paths.items()
            ),
            "generated load",
        )
    body = (folder / "wbc.log").read_text(errors="replace")
    need(
        len(re.findall(r"recompileLibraries'\.+1", body)) == 2
        and body.count("[CppAdInterface] Compiling Shared Library:") == 6,
        "frozen generator",
    )
    return collect(cache)


def prior():
    return Path("../rua-sys0-r4/outputs/SYS0-R4/pilot/codegen")
