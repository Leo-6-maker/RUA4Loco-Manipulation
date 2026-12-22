// Fixed-input cold prediction in an isolated process. No middleware or simulator.
#include <ocs2_ddp/GaussNewtonDDP_MPC.h>
#include <ocs2_mobile_manipulator/MobileManipulatorInterface.h>
#include <ocs2_core/soft_constraint/StateSoftConstraint.h>
#include <ocs2_core/misc/LinearInterpolation.h>
#include <chrono>
#include <iostream>
#include <iomanip>
using namespace ocs2;
int main(int argc,char** argv) {
    const bool geometry=argc==5 && std::string(argv[4])=="--geometry";
    if(argc!=4 && !geometry) return 2;
    mobile_manipulator::MobileManipulatorInterface model(argv[1],argv[2],argv[3]);
    const auto& oc=model.getOptimalControlProblem();
    auto ref=model.getReferenceManagerPtr();
    auto& pre=*oc.preComputationPtr;
    auto& ee=oc.stateSoftConstraintPtr->get<StateSoftConstraint>("endEffector");
    auto& self=oc.stateSoftConstraintPtr->get<StateSoftConstraint>("selfCollision");
    std::cout<<std::setprecision(17);
    auto read=[](int n) {
        vector_t v(n);
        for(int i=0;i<n;++i) if(!(std::cin>>v[i])) throw std::runtime_error("bad input");
        return v;
    };
    double t,epoch,obs;
    if(!(std::cin>>t>>epoch>>obs)) return 3;
    const vector_t x0=read(12), goal=read(7), fixed=read(12), u0=read(12);
    ref->setTargetTrajectories(TargetTrajectories({epoch},{goal},{vector_t::Zero(12)}));
    ref->preSolverRun(t,t+1,x0);
    auto node=[&](const char* name,double at,const vector_t& x,const vector_t& u) {
        const auto& r=ref->getTargetTrajectories();
        pre.request(Request::Cost+Request::SoftConstraint,at,x,u);
        auto diff=ee.get().getValue(at,x,pre);
        auto margin=self.get().getValue(at,x,pre);
        std::cout<<name<<" "<<at<<" "<<x.transpose()<<" "<<u.transpose()<<" "<<diff.transpose()
         <<" "<<margin.minCoeff()<<" "<<ee.getValue(at,x,r,pre)
         <<" "<<oc.stateCostPtr->getValue(at,x,r,pre)<<" "<<oc.costPtr->getValue(at,x,u,r,pre)
         <<" "<<oc.softConstraintPtr->getValue(at,x,u,r,pre)<<" "<<self.getValue(at,x,r,pre);
        pre.requestFinal(Request::Cost+Request::SoftConstraint,at,x);
        std::cout<<" "<<oc.finalSoftConstraintPtr->getValue(at,x,r,pre)<<" "<<oc.finalCostPtr->getValue(at,x,r,pre)<<"\n";
    };
    if(geometry) {
        double index;
        while(std::cin>>index) node("GEOM",index,read(12),vector_t::Zero(12));
        return std::cin.eof()?0:7;
    }
    node("FIXED",obs+.01,fixed,u0);
    const auto& ddp=model.ddpSettings();
    GaussNewtonDDP_MPC mpc(model.mpcSettings(),ddp,model.getRollout(),oc,model.getInitializer());
    auto solver=mpc.getSolverPtr();
    solver->setReferenceManager(ref);
    const auto start=std::chrono::steady_clock::now();
    if(!mpc.run(t,x0)) return 4;
    const auto elapsed=std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count();
    PrimalSolution p;
    solver->getPrimalSolution(t+mpc.getTimeHorizon(),&p);
    const auto& history=solver->getIterationsLog();
    auto value=[](const PerformanceIndex& a){return a.cost+a.equalityLagrangian+a.inequalityLagrangian;};
    if(history.size()<2) return 5;
    auto last=history.back();
    double dc=std::abs(value(last)-value(history[history.size()-2]));
    std::cout<<"STATUS "<<elapsed<<" "<<solver->getNumIterations()<<" "<<last.cost<<" "<<dc<<" "
             <<last.equalityConstraintsSSE<<" "<<ddp.minRelCost_<<" "<<ddp.constraintTolerance_
             <<" "<<last.inequalityConstraintsSSE<<" "<<last.dynamicsViolationSSE<<"\n";
    for(size_t i=0;i<p.timeTrajectory_.size();++i)
        node("KNOT",p.timeTrajectory_[i],p.stateTrajectory_[i],p.inputTrajectory_.at(i));
    auto sample=[&](double at) {
        if(at<p.timeTrajectory_.front() || at>p.timeTrajectory_.back())
            throw std::runtime_error("outside policy");
        vector_t x=LinearInterpolation::interpolate(at,p.timeTrajectory_,p.stateTrajectory_);
        vector_t u=LinearInterpolation::interpolate(at,p.timeTrajectory_,p.inputTrajectory_);
        node("GRID",at,x,u);
    };
    if(std::abs(p.timeTrajectory_.front()-t)>2e-9) return 6;
    sample(p.timeTrajectory_.front());
    for(int i=1;i<=100;++i) sample(t+i*.01);
    for(auto offset:{0.,.01,.15}) sample(obs+offset);
}

