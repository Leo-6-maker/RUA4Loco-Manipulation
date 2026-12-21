#pragma once
#include "handoff_trace.hpp"
#include <ocs2_core/control/LinearController.h>
static handoff_trace::Buffer<256> selectedTrace("selected.map");
template<class Series>
static double at(const Series& s, const std::pair<int,double>& t, int j){
    const size_t a=t.first,b=std::min(a+1,s.size()-1);
    return t.second*s[a](j)+(1.-t.second)*s[b](j);
}
template<class Mrt>
static void captureSelected(const Mrt& mrt,double obs,double eval,double serial){
    const auto &sol=mrt.getPolicy();
    const auto &times=sol.timeTrajectory_;
    auto p=selectedTrace.begin();
    p[1]=handoff_trace::now();p[2]=serial;p[3]=obs;p[4]=eval;
    p[5]=mrt.getCommand().mpcInitObservation_.time;
    p[6]=times.front();p[7]=times.back();p[8]=times.size();
    const auto &perf=mrt.getPerformanceIndices();
    p[9]=perf.cost;p[10]=perf.merit;p[11]=perf.dynamicsViolationSSE;
    p[12]=perf.equalityConstraintsSSE;p[13]=perf.inequalityConstraintsSSE;
    const auto a=ocs2::LinearInterpolation::timeSegment(eval,times);
    const auto b=ocs2::LinearInterpolation::timeSegment(obs,times);
    p[14]=a.first;p[15]=a.second;p[16]=b.first;p[17]=b.second;
    p[18]=static_cast<int>(sol.controllerPtr_->getType());
    p[19]=sol.inputTrajectory_.size();
    for(int j=0;j<12;++j){
        if(sol.inputTrajectory_.size()==times.size())p[20+j]=at(sol.inputTrajectory_,a,j);
        p[32+j]=at(sol.stateTrajectory_,b,j);
        p[44+j]=at(sol.stateTrajectory_,a,j);
        p[56+j]=mrt.getCommand().mpcInitObservation_.state(j);
    }
    if(auto* c=dynamic_cast<const ocs2::LinearController*>(sol.controllerPtr_.get())){
        p[68]=1;
        const auto g=ocs2::LinearInterpolation::timeSegment(eval,c->timeStamp_);
        for(int j=0;j<12;++j){
            p[69+j]=at(c->biasArray_,g,j);
            for(int k=0;k<12;++k){
                auto i=static_cast<size_t>(g.first),n=std::min(i+1,c->gainArray_.size()-1);
                p[81+j*12+k]=g.second*c->gainArray_[i](j,k)+(1.-g.second)*c->gainArray_[n](j,k);
            }
        }
    }
    for(int j=0;j<12;++j) p[225+j]=sol.stateTrajectory_.front()(j);
    p[237]=handoff_trace::now();
    selectedTrace.end(p);
}
