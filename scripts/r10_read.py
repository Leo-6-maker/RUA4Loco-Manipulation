"""Load original pure helpers without importing the unrelated 3-D replay and exit tools."""

import ast
import bisect
import math
import os
import struct
import sys
from pathlib import Path
from types import SimpleNamespace

from r7_common import WS, git, require, sha

from rua.evaluation.r1_request import request
from rua.harness.evidence import angle, canonical

BASE = "9e4f4462b1e1753ca11a14af4f9f4ba39f8c194b"


def definitions(path, names, **deps):
    source = git("show", BASE + ":" + path)
    nodes = [
        n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name in names
    ]
    require(len(nodes) == len(names), path)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), path, "exec"), deps)
    return SimpleNamespace(**{name: deps[name] for name in names})


archive = definitions(
    "scripts/r8_campaign.py", ("save", "index"), os=os, sha=sha, canonical=canonical
)
prefix = definitions(
    "scripts/wbc_prefix.py",
    ("installed", "sample", "preview"),
    WS=WS,
    os=os,
    math=math,
    sys=sys,
    Path=Path,
    bisect=bisect,
    struct=struct,
    need=require,
    sha=sha,
    request=request,
    angle=angle,
)
