"""Compare the observable subset of events.csv to the issued wire payload."""

import csv
import math


def agrees(packet, event):
    op = int(packet[0])
    if (
        int(event["id"]) != packet[1]
        or event["event"] != ("", "submit", "cancel", "grip", "release", "walk")[op]
    ):
        return False
    keys = ("dx", "dy", "dz", "dur") if op in (1, 5) else ("grip",) if op == 3 else ()
    fields = packet[3:7] if op in (1, 5) else packet[7:8] if op == 3 else ()
    return all(
        math.isclose(float(event[key]), v, abs_tol=1e-11, rel_tol=1e-11)
        for key, v in zip(keys, fields, strict=True)
    )


def audit(folder, decisions):
    packets = [d[-1] for d in decisions if d[-1][0]]
    with (folder / "events.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    return len(rows) == len(packets) and all(
        agrees(p, r) for p, r in zip(packets, rows, strict=True)
    )
