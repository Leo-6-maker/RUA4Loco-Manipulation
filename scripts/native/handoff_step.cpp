#include "handoff_trace.hpp"
#include <mujoco/mujoco.h>
static handoff_trace::Buffer<184> steps("steps.map");
extern "C" void __real_mj_step(const mjModel*,mjData*);
extern "C" void __wrap_mj_step(const mjModel* m,mjData* d) {
    if(m->nq!=27 || m->nv!=26 || m->nu!=20){__real_mj_step(m,d);return;}
    auto p=steps.begin();
    p[1]=handoff_trace::now(); p[2]=d->time;
    mju_copy(p+4,d->qpos,27); mju_copy(p+31,d->qvel,26); mju_copy(p+57,d->ctrl,20);
    p[3]=handoff_trace::now();
    __real_mj_step(m,d);
    p[77]=handoff_trace::now(); p[78]=d->time;
    mju_copy(p+79,d->qpos,27); mju_copy(p+106,d->qvel,26);
    mju_copy(p+132,d->actuator_force+12,6);
    mju_copy(p+138,d->qfrc_bias+18,6);
    mju_copy(p+144,d->qfrc_constraint+18,6);
    mju_copy(p+150,d->qfrc_actuator+18,6);
    mju_copy(p+156,d->qacc+18,6);
    p[162]=d->ncon;
    // MuJoCo reports kinematics evaluated before the final integration substep.
    static int site=mj_name2id(m,mjOBJ_SITE,"x5_ee");
    if(site>=0){
        mju_copy(p+163,d->site_xpos+3*site,3);
        mju_copy(p+166,d->site_xmat+9*site,9);
    }
    p[175]=handoff_trace::now();
    steps.end(p);
}
