"""Locate pre-WBC differences on identical integration timestamps. Do not rescore F."""

from itertools import combinations
from types import SimpleNamespace

import numpy as np
from check_e005 import lines, need, read, sha
from grasp_screen import fresh
from handoff_data import csvout
from handoff_layers import stream
from run_grasp import controls


def starts():
    for _, folder in controls():
        hashes = read(folder / "hashes.json")
        for f in ("steps.map", "ros.jsonl"):
            need(sha(folder / f) == hashes[f], f)
        s = stream(SimpleNamespace(folder=folder), "steps", 184)
        keys = {
            v: s[np.searchsorted(s[:, 1], t), 2]
            for t, k, v in lines(folder / "ros.jsonl")
            if k == "key"
        }
        yield folder.name[-8:], s, keys


def divergence():
    for (a, x, k), (b, y, j) in combinations(starts(), 2):
        n = np.searchsorted(x[:, 2], min(k["5"], j["5"]))
        u, v = x[:n], y[:n]
        np.testing.assert_array_equal(u[:, 2], v[:, 2])

        def norm(lo, hi, u=u, v=v):
            return np.linalg.norm(u[:, lo:hi] - v[:, lo:hi], axis=1)

        def first(mask, u=u):
            i = np.flatnonzero(mask)
            return None if not len(i) else u[i[0], 2]

        base = norm(4, 7) * 1000
        tool = norm(163, 166) * 1000
        yield dict(
            a=a,
            b=b,
            initial=norm(4, 31)[0],
            first_ctrl_s=first(norm(57, 77) > 1e-8),
            first_q_s=first(norm(4, 31) > 1e-8),
            first_base20_s=first(base > 20),
            first_tcp20_s=first(tool > 20),
            home_a=k["3"],
            home_b=j["3"],
            wbc_a=k["5"],
            wbc_b=j["5"],
            base_before=base[-1],
            tcp_before=tool[-1],
            delta_x=1000 * (v[-1, 4] - u[-1, 4]),
            last_common=u[-1, 2],
        )


if __name__ == "__main__":
    out = fresh("restart")
    csvout(out / "onset.csv", list(divergence()))
