"""The planner sleeps for real, the observation loop keeps draining live feedback."""

import threading
import time

from script_base import Script as Clean


class Script(Clean):
    def observe(self, row):
        tick = int(row[0])
        if self.state == "waiting" and tick >= self.c["at"][1] - 24:
            if not self.ready.is_set():
                self.state = "failed"
                self.failure = "planner_timeout"
                self.record("planner_timeout", tick=tick)
            else:
                elapsed = (time.monotonic_ns() - self.start) * 1e-9
                assert elapsed >= 10 and tick >= 1360
                self.record("resumed", elapsed=elapsed, tick=tick)
        super().observe(row)
        if tick == 360 and self.state == "waiting":
            self.ready = threading.Event()
            self.start = time.monotonic_ns()

            def deliberation():
                time.sleep(10)
                self.ready.set()

            threading.Thread(target=deliberation, daemon=True).start()
