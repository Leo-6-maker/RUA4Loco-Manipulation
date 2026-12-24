"""Replay deterministic single-writer races at both commit boundaries."""

import json
from dataclasses import replace

from rua.harness.revocation import Authority, Ledger, Permit


def race(case, j):
    auth = Authority("test", "issuer", "receiver", "boot", "enabled")
    p = Permit(auth, "u", 1, 1, 50, "input", b"world")
    g = Ledger(auth)
    out = []

    def stop():
        out.append("stop")

    def cancel():
        result = g.cancel(p, stop)
        out.append(("cancel", result))
        return result

    def packet():
        out.append("wire")

    def release():
        out.append("publish")

    def send(seq=1, t=10, review=lambda: True):
        ok = g.tick(p, seq, lambda: t, review, release)
        out.append(("commit", seq, t, ok))
        return ok

    def bind(t=5):
        result = g.bind(p, t)
        out.append(("bind", t, result))
        return result

    assert g.request(p, 1) == "NEW"
    if case == "X07":
        if j == 1:
            cancel()
        if g.valid(p, 3):
            packet()
        if j == 2:
            cancel()
        bind()
        if j == 3:
            cancel()
        assert send(review=cancel if j == 4 else lambda: True) == (j == 5)
        if j == 5:
            cancel()
        assert ("wire" in out) == (j > 1)
        assert g.query("u") == ("CANCELLED", (1,) if j == 5 else ())
    elif case == "X08":
        assert bind() and send()
        if j in (1, 2, 4):
            q = g.request(replace(p, body=b"other") if j == 2 else p, 12)
            out.append(q)
            assert q == ("CONFLICT" if j == 2 else "QUERY")
            if j == 4:
                cancel()
                assert g.request(replace(p, key="v", seq=2), 14) == "BLOCK"
                out.append("unresolved")
        if j == 3:
            assert send(2) and not send()
        if j in (5, 6):
            cancel()
            if j == 5:
                assert g.retire(p, 1)
                v = replace(p, key="v", seq=2)
                assert g.request(v, 13) == "NEW" and g.bind(v, 14)
                assert not g.retire(p, 1) and g.valid(v, 15)
                out.append("v_unaffected")
            else:
                assert not cancel()
    else:
        if j == 1:
            cancel()
            assert not bind()
        elif j == 2:
            assert not bind(50)
        elif j == 3:
            assert bind() and not send(t=51)
        elif j == 4:
            assert bind() and send(t=49) and not send(2, 50) and not send(2, 51)
        else:
            other = replace(p, authority=replace(auth, owner="another")) if j == 5 else None
            assert not g.bind(other, 4)
            out.append("untrusted_rejected")
    result = dict(
        case=case,
        j=j,
        actual=out,
        query=g.query("u"),
        dispatch=out.count("wire"),
        commits=out.count("publish"),
    )
    g.close()
    return result


if __name__ == "__main__":
    for c, n in (("X07", 5), ("X08", 6), ("X09", 6)):
        for index in range(1, n + 1):
            print(json.dumps(race(c, index)))
