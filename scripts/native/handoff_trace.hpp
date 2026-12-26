#pragma once
#include <chrono>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>
#include <cstdlib>
#include <string>
namespace handoff_trace {
inline double now(){
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}
// Single writer per file. Reserve the mapping at process initialization.
// Every row is complete before the count is published. Read only after exit.
template<int W> struct Buffer {
    static constexpr unsigned capacity=32768;
    unsigned count=0;
    double* base=nullptr;
    double spare[W]{};
    explicit Buffer(const char* name){
        const char* root=std::getenv("RUA_TRACE");
        if(!root) return;
        int fd=open((std::string(root)+"/"+name).c_str(),O_RDWR|O_CREAT|O_EXCL|O_CLOEXEC,0600);
        size_t len=(capacity+1ul)*W*sizeof(double);
        if(fd<0 || ftruncate(fd,len)) std::abort();
        void* data=mmap(nullptr,len,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);
        close(fd);
        if(data==MAP_FAILED) std::abort();
        base=static_cast<double*>(data);
        base[2]=W;
    }
    double* begin(){
        if(!base || count>=capacity){
            if(base) base[1]=1;
            return spare;
        }
        return base+(count+1)*W;
    }
    void end(double* p){
        if(p==spare) return;
        p[0]=++count;
        base[0]=count;
    }
};
}
