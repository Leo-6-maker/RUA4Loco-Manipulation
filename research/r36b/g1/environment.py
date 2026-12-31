"""Read-only host fingerprint. Does not load the plant or execute the XR worker.

Set OMP_NUM_THREADS=OPENBLAS_NUM_THREADS=1 before Python starts. A snapshot
does not constitute authorization or a proof that a later run used this host.
"""

import ctypes
import json
import os
import sys
from importlib.metadata import distributions
from pathlib import Path

import numpy as np

from research.r35b import island13, xr
from research.r35b.b2.intake import digest, require, sha
from research.r36b.allocation import INPUTS, PILOT_SHA, ROOT, allocations


def _summary(data):
    return sha(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def _blas():
    """Interrogate the already mapped NumPy wheel library, not its build default."""
    folder = Path(np.__file__).resolve().parents[1] / "numpy.libs"
    libs = {
        Path(line.split(maxsplit=5)[5].strip())
        for line in Path("/proc/self/maps").read_text().splitlines()
        if "libscipy_openblas" in line
    }
    matching = [p for p in libs if p.parent == folder]
    require(len(matching) == 1, "expected exactly one NumPy OpenBLAS mapping")
    [path] = matching
    lib = ctypes.CDLL(str(path), mode=os.RTLD_NOLOAD)

    def read(key, result):
        fn = getattr(lib, f"scipy_openblas_get_{key}64_")
        fn.argtypes = []
        fn.restype = result
        value = fn()
        return value.decode("ascii") if isinstance(value, bytes) else value

    cfg = read("config", ctypes.c_char_p)
    core = read("corename", ctypes.c_char_p)
    threads = read("num_threads", ctypes.c_int)
    require(core and core in cfg and threads == 1, "unknown BLAS core or unexpected thread count")
    return dict(
        name=path.name,
        sha256=digest(path),
        runtime=cfg,
        actual_core=core,
        actual_threads=threads,
        build=np.__config__.show(mode="dicts")["Build Dependencies"]["blas"][
            "openblas configuration"
        ],
    )


def _numeric():
    settings = {name: os.environ.get(name) for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS")}
    require(all(n == "1" for n in settings.values()), "pin BLAS and OMP threads before Python")
    cpu = np._core._multiarray_umath
    funcs = np.lib.introspect.opt_func_info(signature="float64")
    selected = {
        f: {sig: detail["current"] for sig, detail in variants.items()}
        for f, variants in funcs.items()
    }
    require(selected.get("add", {}).get("ddd") and selected.get("arctan2"), "no SIMD dispatch")
    model = next(
        r.split(":", 1)[1].strip()
        for r in Path("/proc/cpuinfo").read_text().splitlines()
        if r.startswith("model name")
    )
    # Repeatable, non-task numerical check, not a substitute for policy replay.
    matrix = np.arange(37 * 23, dtype=np.float64).reshape(37, 23) / 113.0 - 2.0
    dot = matrix.T @ matrix
    return dict(
        machine=os.uname().machine,
        kernel=os.uname().release,
        model=model,
        libc=os.confstr("CS_GNU_LIBC_VERSION"),
        python=".".join(map(str, sys.version_info[:3])),
        python_sha256=digest(Path(sys.executable).resolve()),
        numpy=np.__version__,
        numpy_core_sha256=digest(Path(cpu.__file__)),
        blas=_blas(),
        threads=settings,
        numpy_cpu_features=sorted(name for name, on in cpu.__cpu_features__.items() if on),
        selected_float64=selected,
        dot_sha256=sha(dot.astype("<f8").tobytes()),
    )


def _sdk():
    cache = Path.home() / ".cache/rua-r18-v2"
    source, env = cache / "xr", cache / "xrenv"
    require(
        "RUA_XR_ROOT" not in os.environ
        and "RUA_XR_PYTHON" not in os.environ
        and source == source.resolve()
        and env == env.resolve(),
        "noncanonical XR input",
    )
    archive = xr._archive(source)
    base = source / "xr-cerebellum/cerebellum"
    namespaces = {
        "execution": base / "platform",
        "rap": source / "rap-runtime/src",
        "cerebellum_robot": base / "robot/src",
    }
    names = [
        *xr.PINNED,
        "rap.model",
        "rap.server",
        "rap.client",
        "rap.protocol.rap_pb2",
        "cerebellum_robot.gateway_pb2_grpc",
        "cerebellum_robot.rap_bindings",
    ]
    modules = {
        key: digest(namespaces[key.split(".")[0]] / (key.replace(".", "/") + ".py"))
        for key in names
    }
    require(all(modules[k] == v for k, v in xr.PINNED.items()), "XR module mismatch")
    [site] = (env / "lib").glob("python*/site-packages")
    packages = {
        dist.name: dist.version
        for dist in distributions(path=[str(site)])
        if dist.name in ("numpy", "grpcio", "protobuf")
    }
    require(len(packages) == 3, "missing XR dependencies")
    binaries = {}
    for pattern in (
        "grpc/_cython/cygrpc*.so",
        "google/_upb/_message*.so",
        "numpy.libs/*openblas*.so",
    ):
        [file] = site.glob(pattern)
        binaries[file.name] = digest(file)
    return dict(
        archive=archive,
        modules=modules,
        packages=packages,
        binaries=binaries,
        interpreter=site.parent.name,
        python_sha256=digest((env / "bin/python").resolve()),
        expected_descriptors=xr.DESCRIPTORS,
        evidence="archive and files only; loaded module and descriptor evidence is in XR loopback",
    )


def _code():
    # Source bytes only. No commit IDs, output files or generated locks in the digest.
    trees = {}
    for folder in ("research/r34", "research/r35b", "research/r36b", "src/rua"):
        files = {str(p.relative_to(ROOT)): digest(p) for p in (ROOT / folder).rglob("*.py")}
        require(files, "missing code")
        trees[folder] = dict(count=len(files), sha256=_summary(files))
    scoring = (
        "research/r35b/judge.py",
        "research/r36b/blind.py",
        "research/r36b/evidence.py",
        "research/r36b/g1/controls.py",
        "research/r36b/g1/contact.py",
        "research/r36b/g1/grade.py",
        "research/r36b/g1/join.py",
    )
    return dict(
        trees=trees,
        scoring={p: digest(ROOT / p) for p in scoring},
        uv_lock=digest(ROOT / "uv.lock"),
    )


def _matrix():
    cells = allocations()
    scripts = {r["template"]: r["script_sha256"] for r in cells}
    require(
        len(cells) == 160
        and len(scripts) == 6
        and digest(INPUTS / "PILOT32.csv") == PILOT_SHA
        and all(
            scripts[r["template"]] == sha(("\n".join(r["disturbances"]) + "\n").encode())
            for r in cells
        ),
        "inconsistent allocation or script",
    )
    return dict(
        pilot_sha256=PILOT_SHA,
        expanded_sha256=_summary(cells),
        cells=len(cells),
        scripts=scripts,
    )


def snapshot():
    """Stable across checkout paths. Joint H2 source and execution SHA are bound separately."""
    runtime = _numeric()
    assets = island13.validate_assets()
    cache = island13._cache(island13._template(island13._paths()))
    require(cache == island13._g2()["private_cache_before_launch"], "changed cache")
    return dict(
        schema="rua.r36b.environment.v1",
        scope="B-side host inputs only",
        runtime=runtime,
        sdk=_sdk(),
        frozen=assets,
        cache=dict(files=len(cache), sha256=_summary(cache)),
        code=_code(),
        matrix=_matrix(),
    )


if __name__ == "__main__":
    print(json.dumps(snapshot(), indent=2, sort_keys=True, allow_nan=False))
