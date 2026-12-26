#include "home_window.hpp"
#include <cassert>
#include <iostream>
#include <iomanip>
using namespace home_window;
int main(){
    unsetenv("RUA_HOME_TEST");
    assert(!candidate());
    Arm q{.1f,.2f,.3f,.4f,.5f,.6f};
    auto setup=[&](){Window x;x.applied(q,true,6,2,3,0.0);return x;};
    for (int delay : {0,1,2,14,1000}) {
        auto x=setup();
        for(int k=0;k<delay+3;++k){
            // A packet can be visible but not validated. Only the stock decision is input.
            bool use=k==delay;
            bool hold=x.choose(true,use,7+k,2,4,.005*(k+1),true);
            assert(hold==(k<delay));
            for(int j=0;j<6;++j){
                float sensed=.001f*(j+k);
                assert(fallback(false,hold,x.saved[j],sensed)==sensed);
                assert(fallback(true,hold,x.saved[j],sensed)==(hold?q[j]:sensed));
            }
        }
    }
    for(int k=0;k<8;k++){
        auto x=setup();
        if(k==0)x.ready=false;
        assert(!x.choose(k!=1,k==2,k==3?9:7,k==4?3:2,k==5?6:4,k==6?.101:.005,k!=7));
        assert(!x.choose(true,false,10,2,4,.110,true));
    }
    // An intervening mode, cancellation, reset, watchdog, protection or external owner
    // wins in the stock selector. No HOME revival even on re-entry.
    for(int why=0;why<6;++why){
        auto x=setup();
        assert(x.choose(true,false,7,2,4,.005,true));
        assert(!x.choose(why==1 || why==2 || why==3,why==2,8,why==1?3:2,
                         why==3?5:4,.010,true));
        assert(!x.choose(true,false,9,2,6,.015,true));
        x.applied(q,true,10,2,7,.020);
        assert(x.choose(true,false,11,2,8,.025,true));
    }
    // Replay all six saved R1 controls on common inputs. Report jumps, never step.
    double home, enc, rest, gain, actual, req;
    int gap;
    std::cout<<std::setprecision(16);
    while(std::cin>>gap>>home>>enc>>rest>>gain>>actual>>req){
        for(bool b : {false,true}){
            float out=gap?fallback(b,true,float(home),float(enc)):float(req);
            double tau=rest+gain*(out-enc);
            if(!b){assert(out==req);assert(std::abs(tau-actual)<1e-5);}
            std::cout<<out<<" "<<tau<<" ";
        }
        std::cout<<"\n";
    }
}
