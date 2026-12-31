"""Optional loopback-only probe. Run once under the shared physics lock, without a plant."""

import json
import struct

from .xr import XRFailure, XRHost


def _walk(cid: int) -> bytes:
    return struct.pack("<12d", 5, cid, 1, 0.15, 0, 0, 0.28, 0, 0, 0, 0, 0)


def main():
    sent = []

    def sink(packet):
        sent.append(packet)
        return True

    host = XRHost(sink)
    failure = XRHost(lambda _packet: False)
    try:
        with host:
            host.submit(_walk(1))
            host.submit(_walk(2))
            host.revoke()
            try:
                host.submit(_walk(3))
            except PermissionError:
                pass
            else:
                raise XRFailure("missing old owner denial")
            host.reauthorize()
            host.submit(struct.pack("<12d", 2, 4, 1, *([0.0] * 9)))
            if len(sent) != 3 or not host.denied:
                raise XRFailure("unexpected dispatch count or missing denial")
        with failure:
            try:
                failure.submit(_walk(5))
            except XRFailure:
                trace = failure.evidence["requests"][-1]
                if not trace["attempted"] or trace["sent"] or trace["terminal"] != "failed":
                    raise
            else:
                raise XRFailure("failed dispatch reported success")
    finally:
        print(
            json.dumps(dict(session=host.evidence, failed_socket=failure.evidence), allow_nan=False)
        )


if __name__ == "__main__":
    main()
