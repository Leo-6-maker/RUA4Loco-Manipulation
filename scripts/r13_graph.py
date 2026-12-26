"""Read only local Jazzy user-space CTF through the installed Babeltrace 1 ABI."""

import ctypes as c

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
    owners = {}
    result = []
    while ev := read(it):
        event = name(ev).decode()
        if event in ("ros2:rcl_node_init", "ros2:rcl_publisher_init", "ros2:rcl_subscription_init"):
            fields = scope(ev, 5)
            handle = integer(field(ev, fields, b"node_handle"))
            if event == "ros2:rcl_node_init":
                require(handle not in owners, "node handle collision")
                owners[handle] = string(field(ev, fields, b"node_name")).decode()
            else:
                result.append(
                    dict(
                        node=owners[handle],
                        topic=string(field(ev, fields, b"topic_name")).decode(),
                        direction="pub" if event == "ros2:rcl_publisher_init" else "sub",
                    )
                )
        require(advance(index) == 0, "truncated")
    fn(ctf, "ctf_iter_destroy", None, ptr)(it)
    fn(base, "context_put", None, ptr)(ctx)
    return result
