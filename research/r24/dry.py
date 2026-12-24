"""No ROS graph. Import path and two-channel guard checks in isolated ROS Python."""

import os
from pathlib import Path

from r12_life import PRIVATE
from r13_environment import island

o = Path(os.environ["O"])
d = o / ("dry" + str(len(list(o.glob("dry*")))))
d.mkdir()
island(
    d,
    Path("scripts"),
    "dry",
    PRIVATE.split("lttng-sessiond")[0]
    + """
mount -n --bind "$WBC_ROOT_R8" "$WBC_ROOT_R8"
mount -n -o remount,bind,ro "$WBC_ROOT_R8"
export PYTHONPATH="$1/../observer:$PYTHONPATH"
/usr/bin/python3 -B - <<'PYDRY'
import online24,ros_probe,r1_probe,r21_reader,r17_feed,r22_clock_guard,channels24,early24,sys0_probe
from pathlib import Path
for m in (ros_probe,r1_probe,r21_reader,r17_feed,r22_clock_guard,channels24,early24):
 print(m.__file__)
 assert Path(m.__file__).resolve().parent==online24.here
assert r1_probe.Trial in sys0_probe.Trial.__mro__
assert r22_clock_guard.ClockReader.__base__==r21_reader.Reader
for name in ['ac','odom']:
 for case in ['stale','missing','normal','switched']:
    stops=[]
    w=early24.Early('run',stops.append)
    assert w.enter(100)
    assert not w.feed(name,'run',1,101,102)
    other='ac' if name=='odom' else 'odom'
    if case=='missing':
        assert not w.check(100000103)
    elif case=='switched':
        assert not w.feed(other,'run2',1,103,104)
    else:
        assert w.feed(other,'run',1,103,104)
        if case=='stale':assert not w.check(100000106)
    assert len(stops)==int(case!='normal'),(case,stops)
print('guards OK')
PYDRY""",
    {},
)
