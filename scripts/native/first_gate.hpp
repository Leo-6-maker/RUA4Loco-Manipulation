#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>

// Local-only stop latch. One outstanding request. Repeated sampling of a
// single acknowledged packet is a hold, never another consumption.
namespace first {
struct Packet {
    double owner,seq,issued,observed,count,q[6],source;
};
struct Gate {
    double owner;
    uint64_t used=0;
    bool active=false,closed=false;
    int fault=0;
    Packet current{};
    explicit Gate(double token):owner(token){}
    bool stop(int code) {
        closed=true;
        active=false;
        if(!fault) fault=code;
        return false;
    }
    bool take(uint64_t serial,const Packet& p,double now,double sim,bool exclusive){
        if(closed||!exclusive||p.owner!=owner||owner<=0) return stop(1);
        if(!serial||p.seq!=serial||serial!=used+1||p.source<=current.source||
           !std::isfinite(p.source)||p.count!=6) return stop(2);
        if(!(p.issued>current.issued && now>=p.issued && now-p.issued<=.100 &&
             p.observed>=current.observed && sim>=p.observed && sim-p.observed<=.100)) return stop(3);
        constexpr double lo[]={-2.094,0,0,-1.671,-1.671,-2.094};
        constexpr double hi[]={3.14159,3.665,3.24,1.671,1.671,2.094};
        for(int i=0;i<6;++i){
            if(!(p.q[i]>=lo[i]&&p.q[i]<=hi[i])) return stop(4);
            if(!active && p.q[i]!=0) return stop(5);
            if(active && std::abs(p.q[i]-current.q[i])>p.observed-current.observed+1e-8)
                return stop(6);
        }
        used=serial;
        current=p;
        active=true;
        return true;
    }
    bool live(double now,double sim,bool exclusive){
        if(!active||closed||!exclusive||!(now>=current.issued&&now-current.issued<=.1&&
             sim>=current.observed&&sim-current.observed<=.1)) return stop(7);
        return true;
    }
};
}

