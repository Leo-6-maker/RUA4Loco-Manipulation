"""Post hoc static error accounting and hand traces, no reclassification or stepping."""

import csv
import sys

import matplotlib.pyplot as plt
import numpy as np
from check_e005 import lines, need, read, sha
from review_sys0 import hand
from sys0_bench import ROOT

from rua.evaluation.record import run_dir


def summarize(rows, run, window):
    steps = np.array([[x[k] for k in ("target", "opt", "command", "applied", "tcp")] for x in rows])
    delta = np.diff(steps, axis=1) * 1000
    np.testing.assert_allclose(delta, [x["world"] for x in rows], atol=1e-7)
    error = delta.sum(axis=1)
    z = delta[:, :, 2].mean(axis=0)
    return dict(
        run=run,
        window=window,
        n=len(rows),
        target_opt=z[0],
        opt_cmd=z[1],
        cmd_applied=z[2],
        applied_tcp=z[3],
        net_z_mm=error[:, 2].mean(),
        rms_mm=np.sqrt(np.mean(np.sum(error**2, axis=1))),
        peak_mm=np.linalg.norm(error, axis=1).max(),
        max_transfer_mm=np.linalg.norm(delta[:, 2], axis=1).max(),
        eval_ms=np.mean([x["eval"] - x["obs"] for x in rows]) * 1000,
        ahead_ms=np.mean([x["arm_time"] - x["obs"] for x in rows]) * 1000,
    )


def main(archive):
    src = ROOT / "archive" / archive
    out = run_dir(ROOT, "figures")
    print(out)
    rows = []
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.3), layout="constrained")
    fig.suptitle(
        "Go2-X5   /   Stationary WBC and unloaded hand preflight", fontsize=16, fontweight="bold"
    )
    colors = ["#226483", "#c34320"]
    for j, doc in enumerate(read(src / "summary.json")):
        key = doc["run"]
        folder = ROOT / "runs" / key
        need(sha(folder / "hashes.json") == doc["frozen"], key)
        for k, h in read(folder / "hashes.json").items():
            need(sha(folder / k) == h, k)
        data = lines(folder / "layers.jsonl")
        need(all(x["payload"] and x["target"] == data[0]["target"] for x in data), key)
        t = doc["actual"]["phase_wall"]
        for label, a, b in [
            ("B", t["B_hold"], t["R1_drift"]),
            ("B_last_s", t["R1_drift"] - 1, t["R1_drift"]),
            ("unloaded", t["R1_drift"], t["E_cancel"]),
        ]:
            rows.append(summarize([x for x in data if a <= x["t"] < b], key, label))
        ax = axes[0]
        ax.plot(
            [x["t"] - t["R1_drift"] for x in data],
            [1000 * np.linalg.norm(np.subtract(x["tcp"], x["target"])) for x in data],
            color=colors[j],
            label=key[-8:],
        )
        if doc["hand"]:
            h = hand(folder)
            h = h[(h[:, 0] >= t["R1_drift"] - 0.3) & (h[:, 0] < t["E_cancel"])]
            ax = axes[1]
            ax.step(
                h[:, 1],
                1.048 + 2000 * h[:, 5],
                where="post",
                color="#647480",
                ls="--",
                label="Requested",
            )
            ax.plot(h[:, 1], 1000 * h[:, 7], color=colors[j], lw=2, label="Measured")
            for e in doc["hand"]:
                ax.scatter(e["effect_sim"], e["actual_mm"], color="#112c42", s=26, zorder=5)
                ax.annotate(
                    f"#{e['seq']}",
                    (e["effect_sim"], e["actual_mm"]),
                    xytext=(-16, 10),
                    textcoords="offset points",
                )
    ax = axes[0]
    ax.axhline(10, ls="--", color="#647480", label="10 mm path budget")
    ax.axvline(0, color="#647480", lw=1)
    ax.set(
        title="Stationary target to TCP distance",
        ylabel="3D distance (mm)",
        xlabel="Wall seconds relative to end of B",
        ylim=(0, 39),
    )
    axes[1].set(
        title="Unloaded aperture  /  dots mark verified effects",
        ylabel="Inner gap (mm)",
        xlabel="Simulation time (s)",
        ylim=(-4, 97),
    )
    for a in axes:
        a.spines[["top", "right"]].set_visible(False)
        a.grid(axis="y", alpha=0.2)
        a.legend(loc="center left" if a is ax else "lower right", framealpha=0.95, fontsize=9)
    fig.savefig(out / "sys0.png", dpi=160)
    with (out / "layers.csv").open("x", newline="") as f:
        table = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        table.writeheader()
        table.writerows(rows)


if __name__ == "__main__":
    main(sys.argv[1])
