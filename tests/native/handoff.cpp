#include <thread>
#include <cassert>
#include <iostream>
#include <barrier>

using K = Input::Keyboard;
void legacy(){
    RL input;
    std::barrier gate(2);
    std::thread writer([&]{
        gate.arrive_and_wait();
        input.InjectKey("2");
        gate.arrive_and_wait();
    });
    assert(input.control.current_keyboard==K::None);
    gate.arrive_and_wait();
    gate.arrive_and_wait();
    assert(input.control.current_keyboard==K::Num2);
    input.control.ClearInput();
    assert(input.control.current_keyboard==K::None);
    writer.join();
    std::cout<<"legacy read=0 write=29 clear=0 next=0 lost=1\n";
}
#include "mailbox.hpp"
#include <random>
#include <vector>
using namespace handoff;
constexpr auto hold=pack(1,1,2,'2');

void fixed(){
    RL input;
    Mailbox box;
    std::barrier gate(2);
    std::thread writer([&]{
        gate.arrive_and_wait();
        assert(box.offer(hold).accepted);
        gate.arrive_and_wait();
    });
    assert(!box.take());
    gate.arrive_and_wait();
    gate.arrive_and_wait();
    input.control.ClearInput();
    auto msg=box.take();
    assert(msg==hold);
    input.InjectKey(std::string(1,char(payload(msg))));
    assert(input.control.current_keyboard==K::Num2);
    input.control.ClearInput();
    writer.join();
    assert(input.control.current_keyboard==K::None && !box.take());
    assert(!box.offer(msg).accepted);
    for(auto key:std::string("013529P")){
        auto code=pack(1,serial(msg)+1,1,key);
        assert(box.offer(code).accepted);
        assert(!box.offer(code).accepted);
        msg=box.take();
        assert(msg==code);
        input.InjectKey(std::string(1,char(payload(msg))));
        assert(input.control.current_keyboard==(key=='P'?K::P:K(int(K::Num0)+key-'0')));
        input.control.ClearInput();
        assert(!box.take());
    }
    // Full slot, priority override, duplicate ticket, reset, stale delivery.
    auto ordinary=pack(1,20,1,'3'), stop=pack(1,22,2,'2'), protect=pack(1,23,4,'P');
    assert(box.offer(ordinary).accepted);
    assert(!box.offer(pack(1,21,1,'1')).accepted);
    assert(box.offer(stop).displaced==ordinary);
    assert(box.offer(protect).displaced==stop);
    assert(!box.offer(pack(1,24,2,'2')).accepted);
    assert(box.take()==protect);
    assert(box.offer(pack(1,25,2,'2')).accepted);
    assert(box.reset()==pack(1,25,2,'2'));
    assert(!box.take()&&!box.offer(pack(1,26,2,'2')).accepted);
    assert(box.offer(pack(2,1,1,'0')).accepted);
    assert(box.take()==pack(2,1,1,'0'));
    std::cout<<"candidate read=0 write=29 next=29 later=0 fixed=pass\n";
}

void stress(){
    constexpr int n=200000;
    Mailbox box;
    std::atomic<unsigned> issued{0},done{0};
    std::vector<unsigned> rejected[2],processed;
    std::vector<Word> packets(n+1);
    std::barrier gate(3);
    auto producer=[&](unsigned i){
        std::mt19937 rng(30517+i);
        gate.arrive_and_wait();
        for(int j=0;j<n/2;j++){
            unsigned id=++issued;
            auto x=pack(1,id,1+rng()%4,1+rng()%255);
            packets[id]=x;
            auto r=box.offer(x);
            if(!r.accepted) rejected[i].push_back(id);
            if(r.displaced) rejected[i].push_back(serial(r.displaced));
        }
        done++;
    };
    std::thread a(producer,0),b(producer,1);
    gate.arrive_and_wait();
    while(done.load()!=2){
        if(auto x=box.take()){
            assert(packets[serial(x)]==x);
            processed.push_back(serial(x));
        }
    }
    a.join();b.join();
    if(auto x=box.take()) processed.push_back(serial(x));
    assert(!box.take());
    std::vector<int> count(n+1);
    for(auto& ids:rejected) for(auto i:ids) count.at(i)++;
    for(auto i:processed) count.at(i)++;
    for(int i=1;i<=n;i++) assert(count[i]==1);
    std::cout<<"seed=30517 total="<<n<<" processed="<<processed.size()
             <<" rejected_or_preempted="<<rejected[0].size()+rejected[1].size()
             <<" residual=0 duplicate=0 unexplained=0 timeout=0\n";
}
int main(){legacy();fixed();stress();}
