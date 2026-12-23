// Isolate the existing scheduler from its controller. Only read a paused passive plant.
#include "loop.hpp"
#include <mujoco/mujoco.h>
#include <fstream>

int main(int argc, char** argv) {
    if (argc!=3) return 1;
    char error[1024] = {};
    auto *m = mj_loadXML(argv[1],nullptr,error,sizeof(error));
    if (!m || m->nu || mjcb_control || m->nq!=1) return 2;
    auto *d = mj_makeData(m);
    if (!d) return 3;
    mj_step(m,d);
    using clock=std::chrono::steady_clock;
    auto start=clock::now();
    std::mutex lock;
    std::condition_variable cv;
    std::ofstream out(argv[2]);
    out.precision(17);
    out << "role,wall_ns,sim_s,position_rad,velocity_rad_s\n";
    int fast=0, slow=0;
    auto record=[&](const char* label,int& count) {
        std::lock_guard<std::mutex> guard(lock);
        out << label << ',' << std::chrono::duration_cast<std::chrono::nanoseconds>(
          clock::now()-start).count() << ',' << d->time << ',' << d->qpos[0] << ','
          << d->qvel[0] << '\n';
        ++count;
        cv.notify_one();
    };
    LoopFunc control("sample_5ms",0.005f,[&]{ record("fast",fast); });
    LoopFunc inference("sample_20ms",0.005f*4,[&]{ record("slow",slow); });
    control.start();
    inference.start();
    {
        std::unique_lock<std::mutex> guard(lock);
        cv.wait_until(guard,start+std::chrono::milliseconds(250),[&]{return slow>=6 && fast>=6;});
    }
    control.shutdown();
    inference.shutdown();
    mj_deleteData(d);
    mj_deleteModel(m);
    return fast>=6 && slow>=6 && out && !control.failed() && !inference.failed() ? 0 : 4;
}
