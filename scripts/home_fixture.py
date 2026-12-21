"""Use only archived control inputs, through the same compiled selector."""

import subprocess

import numpy as np
from handoff_data import BASE, OLD, Trace, csvout, read, sha
from home_history import R1, ROOT, edges

from rua.evaluation.record import run_dir, write_json


def main(out):
    binary = out / "check"
    subprocess.run(
        [
            "c++",
            "-std=c++17",
            "-Wall",
            "-Werror",
            "-I",
            "scripts/native",
            "tests/native/home_window.cpp",
            "-o",
            binary,
        ],
        check=True,
    )
    records = []
    for base, doc in [(BASE, q) for q in OLD] + [
        (R1, read(next(R1.glob("registration/*/verified.json"))))
    ]:
        x = Trace(base, doc)
        i, j = edges(x)
        h = x.c[i - 1, 8:14]
        data = []
        for k in range(i - 1, j + 2):
            c = x.c[k]
            rest = c[68:74] + c[56:62] * (c[14:20] - x.h[k, 139:145])
            data.extend(
                zip(
                    [int(i <= k < j)] * 6,
                    h,
                    x.h[k, 121:127],
                    rest,
                    c[50:56],
                    c[32:38],
                    c[8:14],
                    strict=True,
                )
            )
        text = "".join(" ".join(map(str, row)) + "\n" for row in data)
        result = subprocess.run([binary], input=text, capture_output=True, text=True, check=True)
        y = np.fromstring(result.stdout, sep=" ").reshape(-1, 6, 4)
        assert len(y) == j - i + 3
        np.testing.assert_array_equal(y[[0, -2, -1], :, :2], y[[0, -2, -1], :, 2:])
        np.testing.assert_array_equal(y[1:-2, :, 2], np.tile(h, (j - i, 1)))
        for n in range(1, len(y)):
            change = y[n] - y[n - 1]
            records.append(
                dict(
                    run=x.key,
                    cycle=i + n,
                    phase="first_use" if n == j - i + 1 else "after" if n > j - i + 1 else "gap",
                    A_q=change[:, 0].tolist(),
                    B_q=change[:, 2].tolist(),
                    A_tau=change[:, 1].tolist(),
                    B_tau=change[:, 3].tolist(),
                    J4_A=change[3, 1],
                    J4_B=change[3, 3],
                )
            )
    csvout(out / "fixture.csv", records)
    write_json(out / "verified.json", dict(rows=len(records), test=sha(binary), passed=True))


if __name__ == "__main__":
    out = run_dir(ROOT, "fixture")
    print(out, flush=True)
    main(out)
