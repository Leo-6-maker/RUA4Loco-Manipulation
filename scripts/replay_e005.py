"""Read-only Studio catalogue service for E002B and E005. No live or control routes."""

import json
import sys

from rua.studio.archive import catalogue, replay


def serve(requests):
    records = {}
    for line in requests:
        try:
            action = json.loads(line)
            if action["op"] == "catalogue":
                records = {
                    k: r for k, r in catalogue().items() if r[1] in ("E005", "E002B", "E005-pilot")
                }
                yield ["catalogue", records]
            elif action["op"] == "load":
                key = action["key"]
                yield ["replay", [key, replay(key, records[key][1])]]
            else:
                yield ["error", "Read-only replay"]
        except (KeyError, ValueError, TypeError, OSError) as exc:
            yield ["error", str(exc)]


if __name__ == "__main__":
    for result in serve(sys.stdin):
        print(json.dumps(result, allow_nan=False), flush=True)
