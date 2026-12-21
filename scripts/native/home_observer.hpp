#pragma once
#include "home_window.hpp"
#include "handoff_trace.hpp"
#include <mujoco/mujoco.h>
#include <atomic>
#include <string>

namespace home_window {
static const bool enabled=candidate();
static Window latch;
static unsigned serial=0; // only read and written under the existing arm mutex
static unsigned seen=0;
static bool from_home=false, chosen=false, in_wbc=false, received=false, local=false;
static double observed=0;
static bool layout(const mjModel* m){
    if(m->nq!=27 || m->nv!=26 || m->nu!=20) return false;
    for(int j=0;j<6;++j){
        int a=mj_name2id(m,mjOBJ_JOINT,("x5_joint"+std::to_string(j+1)).c_str());
        if(a!=13+j || m->jnt_qposadr[a]!=19+j || m->jnt_dofadr[a]!=18+j ||
           m->actuator_trnid[2*(12+j)]!=a || m->sensor_objid[12+j]!=a) return false;
    }
    return true;
}
static void reset_cycle(){
    local=from_home=chosen=in_wbc=received=false;
    observed=handoff_trace::now();
}
static void select(bool home,bool wbc,bool use,unsigned cycle,unsigned era,bool ordered){
    from_home=home;
    in_wbc=wbc;
    received=use;
    local=true;
    seen=serial;
    double now=handoff_trace::now();
    chosen=latch.choose(wbc,use,cycle,era,seen,now,ordered && now-observed<=0.1);
}
template<class Vector>
static void capture(double *p,const mjModel* model,const mjData* data,const Vector& q,
                    unsigned cycle,unsigned era){
    static const bool mapped=layout(model);
    bool good=mapped && local && from_home && p[1]-observed<=0.1;
    Arm actual{};
    for(int i=0;i<6;i++){
        actual[i]=q[12+i];
        const double* lim=model->jnt_range+2*(13+i);
        good=good && std::isfinite(actual[i]) && actual[i]>=lim[0] && actual[i]<=lim[1]
           && std::isfinite(data->sensordata[12+i]) && std::isfinite(data->sensordata[30+i])
           && std::isfinite(data->ctrl[12+i]);
    }
    if(!local) latch.waiting=false;
    latch.applied(actual,good,cycle,era,seen,p[1]);
    p[74]=enabled; p[75]=chosen; p[76]=from_home; p[77]=in_wbc; p[78]=received;
    p[79]=latch.last; p[80]=seen; p[81]=era; p[82]=good; p[83]=observed;
    p[84]=mapped; p[85]=local;
}
}

