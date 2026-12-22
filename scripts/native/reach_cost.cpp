// Offline node queries only. Use installed OCS2 cost collections, no ROS graph or solver.
#include <ocs2_mobile_manipulator/MobileManipulatorInterface.h>
#include <ocs2_core/soft_constraint/StateSoftConstraint.h>
#include <iomanip>
#include <iostream>

using namespace ocs2;
int main(int argc, char** argv) {
    if (argc != 4) return 1;
    mobile_manipulator::MobileManipulatorInterface model(argv[1], argv[2], argv[3]);
    const auto& oc = model.getOptimalControlProblem();
    auto ref = model.getReferenceManagerPtr();
    auto& pre = *oc.preComputationPtr;
    auto& ee = oc.stateSoftConstraintPtr->get<StateSoftConstraint>("endEffector");
    auto& self = oc.stateSoftConstraintPtr->get<StateSoftConstraint>("selfCollision");
    auto& post = oc.stateCostPtr->get("armNominalPosture");
    auto& base = oc.stateCostPtr->get("baseTracking");
    std::cout << std::setprecision(17);
    double t;
    int n, dim;
    while (std::cin >> t >> n >> dim) {
        if ((n!=1 && n!=2) || (dim!=7 && dim!=14)) return 2;
        auto read=[](int count) {
            vector_t v(count);
            for(int j=0;j<count;++j) if (!(std::cin>>v[j])) throw std::runtime_error("short input");
            return v;
        };
        vector_t x=read(12), u=read(12);
        TargetTrajectories traj;
        for(int j=0;j<n;++j) {
            double tj;
            std::cin >> tj;
            traj.timeTrajectory.push_back(tj);
            traj.stateTrajectory.push_back(read(dim));
            traj.inputTrajectory.push_back(vector_t::Zero(12));
        }
        ref->setTargetTrajectories(traj);
        ref->preSolverRun(t,t+1.,x);
        const auto& r=ref->getTargetTrajectories();
        pre.request(Request::Cost+Request::SoftConstraint,t,x,u);
        const vector_t error=ee.get().getValue(t,x,pre);
        auto clearance=self.get().getValue(t,x,pre);
        std::cout<<"NODE "<<error.transpose()<<" "<<clearance.minCoeff()
                 <<" "<<ee.getValue(t,x,r,pre)<<" "<<self.getValue(t,x,r,pre)
                 <<" "<<post.getValue(t,x,r,pre)<<" "<<base.getValue(t,x,r,pre)
                 <<" "<<oc.costPtr->getValue(t,x,u,r,pre)
                 <<" "<<oc.softConstraintPtr->getValue(t,x,u,r,pre);
        pre.requestFinal(Request::Cost+Request::SoftConstraint,t,x);
        std::cout<<" "<<oc.finalSoftConstraintPtr->getValue(t,x,r,pre)
                 <<" "<<oc.finalCostPtr->getValue(t,x,r,pre)<<"\n";
    }
}

