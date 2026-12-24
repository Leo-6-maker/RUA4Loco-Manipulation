// Isolated copy only. One worker owns the unmodified solver. No waiting in servo
// after the initial reset. Back pressure skips observations, never resubmits intent.
#include <condition_variable>
#include <thread>
#include <mutex>
using Micros=std::chrono::microseconds;
struct Pipeline {
  struct Frame {
    double sensors[72],anchor[7],step[4],out[41],t;
    bool bind;
    int id;
    Timer::time_point start,end;
  } job{};
  std::mutex mutex;
  std::condition_variable cv;
  bool submitted=false,done=false,quit=false,pending=false;
  std::exception_ptr error;
  double requested[4]{},stamp=0;
  Timer::time_point origin,epoch,applied;
  void *solver;
  std::ofstream stream{"arrival.csv"};
  std::thread thread;
  Pipeline(void* b):solver(b),thread([this](){loop();}) {
    stream << "id,t,submit_us,complete_us,apply_id,apply_us,binding\n";
  }
  ~Pipeline() {
    { std::lock_guard<std::mutex> guard(mutex);quit=true; }
    cv.notify_all();
    thread.join();
  }
  void loop(){
    std::unique_lock<std::mutex> lock(mutex);
    while(true){
      cv.wait(lock,[this](){return quit||(submitted&&!done);});
      if(quit)return;
      lock.unlock();
      try{solve(solver,job.t,job.sensors,job.bind?job.anchor:nullptr,job.step,job.out);}
      catch(...){error=std::current_exception();}
      job.end=Timer::now();
      lock.lock();
      done=true;
      cv.notify_all();
    }
  }
  auto us(Timer::time_point a){return std::chrono::duration_cast<Micros>(a-epoch).count();}
  void apply(int i,double *u){
    if(error)std::rethrow_exception(error);
    check(job.id<=i && job.id+20>i,"stale command");
    std::copy_n(job.out,41,u);
    applied=job.start;
    stream<<job.id<<","<<std::setprecision(17)<<job.t<<","<<us(job.start)<<","<<us(job.end)<<","<<i<<","<<us(Timer::now())<<","<<job.bind<<"\n";
    submitted=done=false;
  }
  void pump(int i,double t,const double *s,bool bind,const double *anchor,const double *step,double* u){
    if(i==0)epoch=origin=Timer::now();
    else std::this_thread::sleep_until(origin+Micros(5000*i));
    std::unique_lock<std::mutex> lock(mutex);
    if(done)apply(i,u);
    if(bind){
      check(!pending,"another intent pending");
      pending=true;
      stamp=t;
      std::copy_n(step,4,requested);
    }
    if(!submitted){
      check(!pending||t-stamp<.1,"intent expired");
      std::copy_n(s,72,job.sensors);
      std::copy_n(anchor,7,job.anchor);
      std::copy_n(requested,4,job.step);
      job.bind=pending;
      pending=false;
      job.id=i;job.t=t;job.start=Timer::now();
      submitted=true;
      cv.notify_all();
    }
    if(!i){
      check(cv.wait_for(lock,Micros(100000),[this](){return done;}),"reset timeout");
      apply(i,u);
      origin=Timer::now();
    }
    check(Timer::now()-applied<Micros(100000) && us(Timer::now())-5000*i<100000 &&
          t-u[18]<.1 && u[21]>t && t>=u[18],"stale or expired asynchronous output");
  }
  void drain(){
    std::unique_lock<std::mutex> lock(mutex);
    check(!pending && (!submitted||cv.wait_for(lock,Micros(100000),[this](){return done;})), "undrained");
    if(error)std::rethrow_exception(error);
    check(!submitted||!job.bind,"unapplied installation");
    stream.flush();
  }
};
