// Standalone headless integration probe. Never linked into a robot controller.
#include <chrono>
#include <cmath>
#include <cstdio>
#include <mutex>
#include <stdexcept>
#include <mujoco/mujoco.h>
#include "array_safety.h"
namespace mj { struct Simulate { using Clock = std::chrono::steady_clock; }; }
namespace mju = ::mujoco::sample_util;
using Clock = mj::Simulate::Clock;
using Seconds = std::chrono::duration<double>;

struct PassiveView {
    int run = 1;
    bool speed_changed = false;
    double measured_slowdown = 0;
    double percentRealTime[1] = {100};
    int real_time_index = 0;
    int refresh_rate = 60;
    char load_error[1024] = {};
    std::recursive_mutex mtx;
    void AddToHistory() {}
    void InjectNoise() {}
};
struct Quota {
    int step = 0, target = 0, single = 0, catchup = 0;
    Clock::time_point deadline = Clock::now()+std::chrono::seconds(3);
    bool available() const {
        if (Clock::now() >= deadline) throw std::runtime_error("wall deadline");
        return step < target;
    }
    void integrate(mjModel* m, mjData* d, bool slow) {
        if (!available() || m->nu || mjcb_control) throw std::runtime_error("forbidden step");
        mj_step(m,d);
        ++step;
        ++(slow ? catchup : single);
        if (std::abs(step*m->opt.timestep - d->time) > 1e-9)
            throw std::runtime_error("time");
    }
};
#include "slice.inc"

int main(int argc, char** argv) {
    if (argc != 2) return 1;
    char error[1024] = {};
    mjModel* m = mj_loadXML(argv[1], nullptr, error, sizeof(error));
    if (!m || m->nu || m->nq != 1 || m->nv != 1 || mjcb_control) return 2;
    mjData* d = mj_makeData(m);
    if (!d) return 3;
    Quota quota;
    PassiveView sim;
    for (int target : {3,28,278}) {
        quota.target = target;
        while (quota.available()) {
            // Controlled 70 ms lag, or an unsynchronized single step.
            cycle(sim,m,d,quota,target==3);
            if (!sim.run) return 4;
        }
        const auto t = d->time, pos = d->qpos[0], vel = d->qvel[0];
        for (int i=0; i<64; ++i) cycle(sim,m,d,quota,i%2==0);
        if (quota.step != target || t!=d->time || pos!=d->qpos[0] || vel!=d->qvel[0])
            return 5;
        std::printf("%d %.17g %.17g %.17g %d %d\n",target,t,pos,vel,quota.single,quota.catchup);
    }
    mj_deleteData(d);
    mj_deleteModel(m);
    return quota.single==3 && quota.catchup==275 ? 0 : 6;
}
