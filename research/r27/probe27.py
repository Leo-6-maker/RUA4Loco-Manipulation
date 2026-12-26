"""Isolated executable transport tests. Never load in an installed or live graph."""

from script_base import Script as Clean


class Script(Clean):
    def observe(self, row):
        super().observe(row)
        tick = int(row[0])
        if tick == 410:
            assert self.state == "waiting" and self.bus.snap.version == 2
            self.record("delayed", tick=tick, original=2)
            self.emit(1, 2, 1, 460, 0, 0.002, 2, self.c["correction"])
        if tick == 440:
            assert self.state == "second" and self.bus.serial == 4
            self.record("repeat_packet", tick=tick, original=4)
            self.emit(1, 4, 2, 460, 0, self.c["goals_mm"][-1] * 0.001, 2, self.c["correction"])
        if tick == 470:
            assert self.bus.active == "two"
            self.record("overlap_probe", tick=tick)
            self.emit(1, 5, 2, 480, 0, 0.001, 2, self.c["correction"])
