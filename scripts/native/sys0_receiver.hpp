#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>

namespace sys0 {
struct Receiver {
    uint64_t last = 0;
    double target = 0, command = 0, sim = -1;
    int receive(uint64_t id, double issued, double now, double travel) {
        if (id <= last) return -1;
        if (!std::isfinite(issued) || !(now >= issued && now-issued <= 0.100)) return -2;
        if (!(travel >= 0 && travel <= .044)) return -3;
        last = id;
        target = travel;
        return 1;
    }
    double step(double t) {
        double delta = sim < 0 ? 0 : std::max(0.,t-sim)*.040;
        sim = t;
        command += std::min(delta, std::max(-delta, target-command));
        return command;
    }
};
}
