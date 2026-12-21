#pragma once
#include "sys0_receiver.hpp"
#include <mujoco/mujoco.h>
#include <chrono>
#include <string>
#include <cstdlib>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>

namespace sys0 {
// Single producer, one outstanding command. Header uses aligned u64 counters.
// The process owns only the two newly appended actuators.
constexpr size_t width=224, capacity=65536;
struct Hand {
    Receiver rx;
    double* map;
    uint64_t packets=0, n=0;
    int drive[2], encoder[2], pads[2], feet[4], floor, tip[2];
    explicit Hand(const mjModel* m) {
        auto id=[&](int kind,const char* name){
            auto k=mj_name2id(m,kind,name);
            if(k<0) std::abort();
            return k;
        };
        if(m->nq!=27 || m->nv!=26 || m->nu!=20 || m->nsensordata!=72 || m->jnt_type[0]!=mjJNT_FREE) std::abort();
        for(int j=0;j<2;++j){
            int joint=id(mjOBJ_JOINT,j?"joint8":"gripper_joint");
            drive[j]=id(mjOBJ_ACTUATOR,j?"right_drive":"left_drive");
            int sensor=id(mjOBJ_SENSOR,j?"right_encoder":"left_encoder");
            encoder[j]=m->sensor_adr[sensor];
            pads[j]=id(mjOBJ_GEOM,j?"right_surface":"left_surface");
            tip[j]=id(mjOBJ_SITE,j?"right_inner":"left_inner");
            if(m->jnt_qposadr[joint]!=25+j || m->actuator_trnid[2*drive[j]]!=joint ||
               drive[j]!=18+j || m->sensor_objid[sensor]!=joint || encoder[j]!=70+j) std::abort();
        }
        floor=id(mjOBJ_GEOM,"floor");
        const char* names[]={"FL","FR","RL","RR"};
        for(int j=0;j<4;++j) feet[j]=id(mjOBJ_GEOM,names[j]);
        std::string file=std::string(std::getenv("RUA_TRACE"))+"/hand.map";
        int fd=open(file.c_str(),O_RDWR|O_CREAT|O_EXCL|O_CLOEXEC,0600);
        size_t size=(capacity+1)*width*sizeof(double);
        if(fd<0 || ftruncate(fd,size)) std::abort();
        map=(double*)mmap(nullptr,size,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
        close(fd);
        if(map==MAP_FAILED) std::abort();
    }
    void sample(const mjModel* m,mjData* d) {
        double now=std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
        auto head=reinterpret_cast<uint64_t*>(map);
        if(n>=capacity) { __atomic_store_n(head+1,1,__ATOMIC_RELEASE); return; }
        auto packet=__atomic_load_n(head+2,__ATOMIC_ACQUIRE);
        int ack=0;
        if(packet!=packets){
            ack=packet==packets+1 ? rx.receive(head[3],map[4],now,map[5]) : -4;
            packets=packet;
        }
        double command=rx.step(d->time);
        d->ctrl[drive[0]]=d->ctrl[drive[1]]=command;
        auto p=map+(++n)*width;
        p[0]=now; p[1]=d->time; p[2]=packets; p[3]=ack; p[4]=rx.last;
        p[5]=rx.target; p[6]=command;
        p[7]=mju_dist3(d->site_xpos+3*tip[0],d->site_xpos+3*tip[1]);
        p[8]=d->sensordata[encoder[0]]; p[9]=d->sensordata[encoder[1]];
        unsigned support=0, contact=0;
        for(int i=0;i<d->ncon;++i) {
            int a=d->contact[i].geom[0], b=d->contact[i].geom[1];
            for(int j=0;j<4;++j) if((a==floor && b==feet[j])||(b==floor && a==feet[j])) support|=1u<<j;
            for(int j=0;j<2;++j) if(a==pads[j] || b==pads[j]){
                contact|=1u<<j; p[12+j]=1+(a==pads[j]?b:a);
            }
        }
        p[10]=support; p[11]=contact;
        p[14]=m->nq; p[15]=d->ncon;
        mju_copy(p+16,d->qpos,27); mju_copy(p+43,d->qvel,26);
        mju_copy(p+69,d->ctrl,20); mju_copy(p+89,d->actuator_force,20);
        mju_copy(p+109,d->sensordata,72);
        for(int j=0;j<4;++j) mju_copy3(p+181+3*j,d->geom_xpos+3*feet[j]);
        __atomic_store_n(head,n,__ATOMIC_RELEASE);
    }
};
inline void capture(const mjModel* m,mjData* d){
    static Hand h(m);
    h.sample(m,d);
}
}
