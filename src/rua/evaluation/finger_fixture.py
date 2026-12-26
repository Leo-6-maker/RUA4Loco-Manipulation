"""Transport-free scripted hand fixture. All values here are synthetic, never physics."""

from dataclasses import replace

from rua.harness.finger import BASE, FingerFrame


class Fixture:
    is_fixture = True
    episode = "synthetic"

    def __init__(self, *, interrupted=None, stale=False):
        self.interrupted = interrupted
        self.stale = stale
        self.stamp = 10.0
        self.reads = 0
        self.calls = []
        self.history = []
        self.frame = FingerFrame(
            self.episode,
            200,
            self.stamp,
            0.4,
            0,
            0,
            0,
            0.0,
            0.0,
            (0.0, 0.0),
            BASE,
            (0.0, 0.0),
            (0.0, 0.0),
            15,
            False,
            True,
            False,
            True,
            "empty",
        )

    def observe(self):
        if self.stale and not self.calls:
            return replace(self.frame, wall=self.stamp - 0.35, sim=0.05, row=25)
        return self.frame

    def now(self):
        return self.stamp

    def reread(self):
        self.reads += 1
        return self.frame

    def start(self, request):
        self.calls.append(request)
        self.history.append(("attempt", request.request, self.stamp))

    def stream(self):
        req = self.calls[-1]
        target = req.parameters["travel_m"]
        k = req.parameters["index"]
        value = self.frame.drive
        arrived = None
        while self.stamp < req.deadline:
            if self.interrupted == k and self.frame.packet == k:
                raise OSError("fixture interrupted after receipt")
            self.stamp += 0.002
            value += max(-0.00008, min(0.00008, target - value))
            if abs(value - target) < 1e-10:
                value = target
                if arrived is None:
                    arrived = self.stamp
            self.frame = replace(
                self.frame,
                packet=k,
                used=k,
                ack=int(self.frame.packet != k),
                target=target,
                drive=value,
                gap=BASE + value * 2,
                enc=(value, value),
                wall=self.stamp,
                sim=self.frame.sim + 0.002,
                row=self.frame.row + 1,
            )
            if self.frame.ack:
                self.history.append(("consume", req.request, self.stamp))
            report = arrived is not None and self.stamp - arrived >= 0.15 - 1e-9
            yield self.frame, report
