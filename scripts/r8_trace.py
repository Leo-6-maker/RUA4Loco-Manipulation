"""Read only local Jazzy user-space CTF through the installed Babeltrace 1 ABI."""

import ctypes as c
from collections import Counter

from r8_campaign import require


def decode(folder):
    ptr, text, num = c.c_void_p, c.c_char_p, c.c_uint64
    base = c.CDLL("libbabeltrace.so.1", mode=c.RTLD_GLOBAL)
    ctf = c.CDLL("libbabeltrace-ctf.so.1", mode=c.RTLD_GLOBAL)

    def fn(lib, name, ret, *args):
        f = getattr(lib, "bt_" + name)
        f.restype, f.argtypes = ret, args
        return f

    ctx = fn(base, "context_create", ptr)()
    (meta,) = folder.rglob("metadata")
    require(
        ctx
        and fn(base, "context_add_trace", c.c_int, ptr, text, text, ptr, ptr, ptr)(
            ctx, bytes(meta.parent), b"ctf", None, None, None
        )
        >= 0,
        "trace",
    )
    it = fn(ctf, "ctf_iter_create", ptr, ptr, ptr, ptr)(ctx, None, None)
    require(it, "iterator")
    read = fn(ctf, "ctf_iter_read_event", ptr, ptr)
    scope = fn(ctf, "ctf_get_top_level_scope", ptr, ptr, c.c_int)
    field = fn(ctf, "ctf_get_field", ptr, ptr, ptr, text)
    name = fn(ctf, "ctf_event_name", text, ptr)
    integer = fn(ctf, "ctf_get_uint64", num, ptr)
    string = fn(ctf, "ctf_get_string", text, ptr)
    advance = fn(base, "iter_next", c.c_int, ptr)
    index = fn(ctf, "ctf_get_iter", ptr, ptr)(it)
    counts, topics, received, pubs = Counter(), {}, Counter(), []
    while ev := read(it):
        event = name(ev).decode()
        counts[event] += 1
        if event in ("ros2:rcl_publisher_init", "ros2:rcl_publish"):
            fields = scope(ev, 5)
            require(fields, "payload")
            handle = field(ev, fields, b"publisher_handle")
            require(handle, "publisher")
            key = integer(handle)
            if event.endswith("_init"):
                topic = field(ev, fields, b"topic_name")
                require(topic, "topic")
                topics[key] = string(topic).decode()
                pubs.append(topics[key])
            else:
                received[topics.get(key, "UNKNOWN")] += 1
        require(advance(index) == 0, "truncated trace")
    fn(ctf, "ctf_iter_destroy", None, ptr)(it)
    fn(base, "context_put", None, ptr)(ctx)
    return dict(
        counts=dict(counts),
        publishers=pubs,
        rcl_publishes=dict(received),
        discard_zero="Discarded events: 0" in (folder / "island.log").read_text(),
    )


if __name__ == "__main__":
    import sys

    from r8_campaign import ROOT

    print(decode(ROOT / ("D-" + sys.argv[1])))
