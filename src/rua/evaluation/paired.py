"""Pair reports without treating missing outcomes as failures."""


def fraction(n, d):
    return n / d if d else None


def rates(pairs):
    def count(a, b):
        return sum(report == a and truth == b for report, truth in pairs)

    tp = count("PASS", "PASS")
    fp = count("PASS", "FAIL")
    fn = count("FAIL", "PASS")
    tn = count("FAIL", "FAIL")
    known = sum(b in ("PASS", "FAIL") for a, b in pairs)
    return dict(
        n=len(pairs),
        scorable=known,
        tp=tp,
        fp=fp,
        fn=fn,
        tn=tn,
        unknown_reports=sum(a not in ("PASS", "FAIL") for a, b in pairs),
        coverage=fraction(tp + fp + fn + tn, known),
        false_success_rate=fraction(fp, tp + fp),
        false_rejection=fraction(fn, sum(b == "PASS" for a, b in pairs)),
        sensitivity_failure=fraction(tn, sum(b == "FAIL" for a, b in pairs)),
        missed_failure=fp,
    )


def paired(a, b):
    return all(
        k in a and k in b and a[k] == b[k]
        for k in (
            "task",
            "verification",
            "deadline",
            "pair",
            "condition",
            "provider",
            "seed",
            "startup",
            "scene",
        )
    )


def finalize(owned, source, output, blocked):
    import json
    from hashlib import sha256

    with owned():
        data = source.read_bytes()
        report = dict(
            blocked=blocked,
            source=sha256(data).hexdigest(),
            partial=not data.endswith(b"\n"),
            rows=len(data.splitlines()),
        )
        with output.open("x") as f:
            json.dump(report, f)
