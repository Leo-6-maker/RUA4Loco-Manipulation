#pragma once
#include "first_gate.hpp"
#include "handoff_trace.hpp"
#include <mujoco/mujoco.h>
#include <atomic>
#include <cstring>
#include <signal.h>
namespace first {
constexpr int width=112;
inline std::atomic<bool> conflict{false};
struct Bus {
    Gate gate;
    double* base;
    uint64_t* head;
    int n=0;
    bool mode=false;
    int supervisor;
    Bus():gate(std::strtoul(std::getenv("R5_OWNER"),nullptr,10)),supervisor(getppid()){
        auto file=std::string(std::getenv("RUA_TRACE"))+"/owner.map";
        int fd=open(file.c_str(),O_RDWR|O_CREAT|O_EXCL|O_CLOEXEC,0600);
        size_t length=sizeof(double)*width*32769;
        if(fd<0||ftruncate(fd,length)) std::abort();
        base=(double*)mmap(nullptr,length,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
        close(fd);
        if(base==MAP_FAILED) std::abort();
        head=reinterpret_cast<uint64_t*>(base);
    }
    void fault(int code){
        gate.stop(code);
        __atomic_store_n(head+2,(uint64_t)gate.fault,__ATOMIC_RELEASE);
    }
    int update(bool enabled,bool unavailable,double sim){
        mode=enabled;
        const auto now=handoff_trace::now();
        if(!enabled){
            if(gate.active) gate.stop(0);
            return 0;
        }
        if(unavailable||conflict.load()||getppid()!=supervisor||kill(supervisor,0)!=0){
            fault(8);return -1;
        }
        auto id=__atomic_load_n(head,__ATOMIC_ACQUIRE);
        bool fresh=id!=gate.used;
        if(fresh){
            Packet p;
            std::memcpy(&p,base+4,sizeof(p));
            if(p.source>n || !gate.take(id,p,now,sim,true)){fault(9);return -1;}
        }
        if(!gate.live(now,sim,true)){fault(10);return -1;}
        return fresh?1:0;
    }
    void record(const mjModel* m,mjData* d,unsigned cycle,unsigned long infer){
        if(n>=32768||m->nv!=26||m->nu!=20) std::abort();
        auto p=base+width*(++n);
        p[0]=handoff_trace::now();p[1]=d->time;p[2]=cycle;p[3]=infer;
        p[4]=gate.active;p[5]=gate.used;p[6]=gate.current.issued;p[7]=gate.current.source;
        static int ee=mj_name2id(m,mjOBJ_SITE,"x5_ee");
        static int seat=mj_name2id(m,mjOBJ_BODY,"x5_base_link");
        static int imu=mj_name2id(m,mjOBJ_SITE,"imu");
        if(ee<0||seat<0||imu<0) std::abort();
        mju_copy3(p+8,d->site_xpos+3*ee);
        mju_copy(p+11,d->site_xmat+9*ee,9);
        mju_copy3(p+20,d->xpos+3*seat);
        mju_copy(p+23,d->xmat+9*seat,9);
        mju_copy3(p+32,d->site_xpos+3*imu);
        double jp[78],jr[78];
        mj_jacSite(m,d,jp,jr,ee);
        for(int i=0;i<3;++i){
            mju_copy(p+35+i*6,jp+i*26+18,6);
            mju_copy(p+53+i*6,jr+i*26+18,6);
        }
        mju_copy(p+71,d->qfrc_bias+18,6);
        mju_copy(p+77,d->sensordata+12,6);
        mju_copy(p+83,d->sensordata+30,6);
        mju_copy(p+89,d->ctrl+12,6);
        mju_copy(p+95,gate.current.q,6);
        p[101]=gate.fault;p[102]=gate.closed;p[103]=conflict.load();
        mju_copy(p+104,d->actuator_force+12,6);
        p[110]=gate.current.observed;
        __atomic_store_n(head+3,(uint64_t)n,__ATOMIC_RELEASE);
        __atomic_store_n(head+1,gate.used,__ATOMIC_RELEASE);
    }
};
inline Bus& bus(){static Bus b;return b;}
}

