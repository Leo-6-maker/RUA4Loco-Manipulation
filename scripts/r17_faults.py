"""Reorder captured receipts at a private, inert Harness sink. No native topics."""

import json
from pathlib import Path
from time import monotonic_ns

from r8_life import isolated

from rua.harness.continuous import Request, Transaction
from rua.harness.installation import Installation


def exercise(node, ros):
    from std_msgs.msg import String

    prior = [
        json.loads(line)
        for line in Path("../r17_mpc-X0dual1/events.jsonl").read_text().splitlines()
    ]
    reset, first, second, held = [r["digest"] for r in prior if r["event"] == "carry"]
    assert len(set([reset, first, second, held])) == 4
    src = "/r17/test_receipts"
    pub = node.create_publisher(String, src, 10)
    received = []

    def take(msg):
        incoming = json.loads(msg.data)
        at = monotonic_ns()
        received.append(dict(data=incoming, ns=at))

    node.create_subscription(String, src, take, 10)
    records = []
    for name in (
        "before_reset",
        "same_value_old_epoch",
        "old_after_cancel",
        "reset_overwrite",
        "renewal_gap",
        "duplicate",
        "ack_lost",
        "cancel_first",
        "reenable_old",
        "dimension_residue",
        "shutdown_late",
    ):
        now = monotonic_ns()
        t = Transaction(Request(name, "e1", 1, "a", "source", now, now + 100_000_000, b"unit"))
        c = Installation(t, "boot", "WBC1", now + 500_000_000, 14)
        sent = []

        def offer(c=c, name=name, sent=sent):
            return c.send(
                monotonic_ns(), "boot", "WBC1", "a", name != "before_reset", True, sent.append
            )

        if name == "cancel_first":
            c.cancel(monotonic_ns())
        submitted = offer()
        if name in ("before_reset", "cancel_first"):
            assert not submitted and not sent
        else:
            assert submitted and len(sent) == 1
            if name == "duplicate":
                assert not offer() and len(sent) == 1
            elif name == "ack_lost":
                assert not offer() and c.outcome()["installation"] == "UNKNOWN"
            else:
                assert t.receipt(monotonic_ns(), "e1", t.request.key)
                assert c.window(monotonic_ns(), "boot", "WBC1", 1, first, 14)
                if name in ("old_after_cancel", "shutdown_late"):
                    c.cancel(monotonic_ns())
                token = reset if name == "reset_overwrite" else first
                payload = dict(
                    digest=token,
                    boot="old" if name == "same_value_old_epoch" else "boot",
                    mode="WBC2" if name == "reenable_old" else "WBC1",
                )
                pub.publish(String(data=json.dumps(payload)))
                while not received:
                    assert monotonic_ns() - now < 400_000_000
                    ros.spin_once(node, timeout_sec=0.005)
                record = received.pop()
                assert record["data"] == payload
                installed = c.carried(
                    record["ns"], payload["boot"], payload["mode"], 1, payload["digest"]
                )
                if name in ("dimension_residue", "renewal_gap"):
                    assert installed
                    if name == "renewal_gap":
                        assert not c.window(monotonic_ns(), "boot", "WBC1", 3, second, 14)
                    else:
                        assert not c.window(monotonic_ns(), "boot", "WBC1", 2, held, 7)
                else:
                    assert not installed
                assert c.rejected and c.closed
        records.append(
            dict(
                name=name,
                scope="synthetic receipt, no actuator",
                sends=len(sent),
                events=c.journal,
                outcome=c.outcome(),
                verified_rejection=True,
            )
        )
    return records


def main():
    isolated()
    import rclpy

    rclpy.init()
    node = rclpy.create_node("inert_receipts")
    try:
        data = exercise(node, rclpy)
        Path("counterexamples.json").write_text(json.dumps(data))
        Path("summary.json").write_text(json.dumps(dict(rejections=len(data), controls=0)))
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
