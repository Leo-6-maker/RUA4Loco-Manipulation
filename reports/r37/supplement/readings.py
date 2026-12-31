"""Extract S2 predictions and independent physical labels from immutable archives."""

import argparse
from pathlib import Path

from research.r37.records import check, csvfile, save

from .hold import drop_checks, held_paths
from .sensing import archive_traces, camera
from .sources import cohort_digest, observed, output, stamp, state
from .verification import decisions, summary


def extract(dest):
    root = output(dest)
    checks = []
    points = []
    population = []
    spans = []
    codes = []
    examples = []
    last = None
    for tag, p, c, r, assets in observed():
        if last != tag["group"]:
            print("Archival cohort", tag["group"], flush=True)
            last = tag["group"]
        trace, actions = archive_traces(tag, r)
        ori = stamp(p)
        meta = dict(
            tag,
            input_sha256=cohort_digest(assets),
            origin=ori,
            kind="sync_reconstructed" if tag["group"] == "R34" else "published_and_hash_verified",
        )
        if ori is None:
            check(tag["name"] == "D34_F4_switch_plus_nudge_s5_H1", "missing origin")
            population.append(dict(meta, status="no_origin", verification_points=0))
            continue
        s = state(p)
        views = camera(tag, p, c, r, s, ori)
        post = s[ori:]
        preds, amount = decisions(tag, trace, actions, views, post)
        points.extend(preds)
        triggers = drop_checks(tag, trace, actions, views, post)
        checks.extend(triggers)
        intervals, compressed, losses = held_paths(tag, p, trace, views, post, ori)
        spans.extend(intervals)
        codes.extend(compressed)
        examples.extend(losses)
        population.append(
            dict(
                meta,
                status="recorded",
                **amount,
                frames=len(views),
                selections=sum(v.selected for v in views.values()),
                detectors=len(triggers),
                lifts=len(intervals),
            )
        )
    check(len(population) == 167, "incomplete source")
    for label, table in [
        ("population", population),
        ("verification", points),
        ("hold_decisions", checks),
        ("hold_segments", spans),
        ("hold_spans", codes),
        ("loss_examples", examples),
    ]:
        print(label, len(table), flush=True)
        csvfile(root / (label + ".csv"), table)
    summary(points)
    save(
        root / "counts.json",
        dict(
            records=len(population),
            rows=len(points),
            checks=len(checks),
            lift_starts=len(spans),
            hold_ticks=sum(z["observed"] for z in spans),
            separate_examples=len(examples),
        ),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path)
    extract(cli.parse_args().destination)
