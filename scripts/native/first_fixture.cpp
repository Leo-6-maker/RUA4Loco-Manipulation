#include "first_gate.hpp"
#include <cassert>
#include <iostream>
using namespace first;
int main(){
    const Packet home{88,1,1,.1,6,{0,0,0,0,0,0},1};
    Gate good(88);
    assert(good.take(1,home,1.001,.104,true));
    assert(good.live(1.009,.110,true));
    for(int i=0;i<13;++i){
        Gate g=good;
        auto b=home; b.seq=2; b.source=2; b.issued=1.01; b.observed=.11;
        if(i==0) b.seq=1;
        if(i==1) b.seq=3;
        if(i==2) b.count=5;
        if(i==3) b.owner=11;
        if(i==4) b.q[0]=NAN;
        if(i==5) b.observed=.12;
        if(i==6) b.issued=1.2;
        if(i==7) b.issued=.9;
        if(i==8) b.q[2]=-.001;
        if(i==9) b.q[3]=.03;
        if(i==10) g.stop(0);
        if(i==11) b.source=1;
        assert(!g.take(2,b,1.011,.112,i!=12));
        assert(g.closed && !g.active && g.used==1);
    }
    Gate t=good;
    assert(!t.live(1.101,.15,true));
    Gate s=good;
    assert(!s.live(1.02,.13,false));
    Gate a(88);
    auto gap=home;gap.q[3]=-.052;
    assert(!a.take(1,gap,1.001,.101,true));
    Packet next{88,2,1.02,.12,6,{0,0,.001,0,0,0},2};
    assert(good.take(2,next,1.021,.121,true));
    good.stop(0);
    assert(!good.live(1.023,.124,true));
    std::cout<<"home, unique use, 13 rejections, expiry, lost ownership, support gap, stop PASS\n";
}
