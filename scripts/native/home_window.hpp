#pragma once
#include <array>
#include <cmath>
#include <cstdlib>
#include <cstring>

namespace home_window {
using Arm = std::array<float,6>;
inline bool candidate(){
    const auto s=std::getenv("RUA_HOME_TEST");
    if(!s || std::strcmp(s,"A")==0) return false;
    if(std::strcmp(s,"B")==0) return true;
    std::abort();
}
// Called on the single RobotControl thread. Mode serial is sampled under the
// existing arm mutex. The last HOME must have actually completed SetCommand.
struct Window {
    Arm saved{};
    unsigned last=0, era=0, serial=0;
    double stamp=0;
    bool ready=false, waiting=false;
    bool choose(bool wbc,bool use,unsigned cycle,unsigned generation,unsigned mode,
                double now,bool observation){
        const bool same=generation==era && observation;
        if(!same || !wbc || use) waiting=false;
        else if(ready) waiting=cycle==last+1 && mode==serial+1 &&
              now>=stamp && now-stamp<=0.1;
        else if(mode!=serial+1) waiting=false;
        ready=false;
        return waiting;
    }
    void applied(const Arm& q,bool valid,unsigned cycle,unsigned generation,unsigned mode,double now){
        ready=valid;
        if(valid){
            saved=q; last=cycle; era=generation; serial=mode; stamp=now;
            waiting=false;
        }
    }
};
inline float fallback(bool enabled,bool waiting,float old,float sensed){
    return enabled && waiting ? old : sensed;
}
}

