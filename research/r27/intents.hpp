// Simulation-only admission at the local drive boundary. No waiting on Agent or network.
#include <sys/socket.h>
#include <deque>
#include <set>
#include <cerrno>
struct Order {
  double op,id,version,when,relative,z,law,dx,dy,dz,token;
};
struct Inbox {
  const int fd=std::stoi(std::getenv("CHANNEL"));
  const int token=std::stoi(std::getenv("TOKEN"));
  std::deque<Order> q;
  std::set<int> used;
  int epoch=1,n=0,last=-10000,status=0;
  double goal[3]={},origin[3]={},peak=0,cmd[3]={};
  std::ofstream log{"effect.csv"};
  Inbox(){
    log<<"tick,mono_ns,event,id,version,x,y,z,gx,gy,gz,ux,uy,uz,peak\n"<<std::setprecision(17);
  }
  static long stamp(){return std::chrono::duration_cast<std::chrono::nanoseconds>(Timer::now().time_since_epoch()).count();}
  void emit(int tick,const char *ev,int id,const double *p){
    log<<tick<<","<<stamp()<<","<<ev<<","<<id<<","<<epoch;
    for(int j=0;j<3;j++)log<<","<<p[j];
    for(double x:goal)log<<","<<x;
    for(double x:cmd)log<<","<<x;
    log<<","<<peak<<"\n";
  }
  void measure(int step,const double *p){
    if(status==1 && step>=last*5+1300 && step<=last*5+1800)
      peak=std::max(peak,mju_dist3(goal,p));
  }
  int poll(int t,const double *p,double *step,const double *u,int mode,int duration){
    if(t==0){std::copy_n(p,3,origin);std::copy_n(p,3,goal);emit(t,"origin",0,p);}
    if(status==1 && t==last+360){
      status=peak<=.000500000000001?2:3;
      emit(t,"verify",n,p);
    }
    for(int i=0;i<16;i++){
      Order v{};
      auto size=recv(fd,&v,sizeof(v),MSG_DONTWAIT|MSG_TRUNC);
      if(size<0 && (errno==EAGAIN||errno==EWOULDBLOCK))break;
      check(size==sizeof(v),"agent closed or invalid packet");
      for(double x:{v.op,v.id,v.version,v.when,v.relative,v.z,v.law,v.dx,v.dy,v.dz,v.token})
        check(std::isfinite(x),"nonfinite");
      check(v.id>=1 && v.id<1000000 && int(v.id)==v.id,"id");
      if(mode!=2||v.token!=token||v.version!=epoch){emit(t,"wrong_generation",v.id,p);continue;}
      if(used.count(v.id)){emit(t,"replayed",v.id,p);continue;}
      used.insert(v.id);
      if(v.op==3){
        ++epoch;q.clear();status=4;emit(t,"release",v.id,p);return 2;
      }
      if(v.op==2){
        ++epoch;
        for(auto old:q)emit(t,"revoked",old.id,p);
        q.clear();emit(t,"revoke",v.id,p);
        if(status==1){status=4;return 2;}
        continue;
      }
      if(v.op!=1||v.when<t||v.when<0||v.when+360>duration||int(v.when)!=v.when||
         (v.relative!=0&&v.relative!=1)||fabs(v.z)>.005000001||
         (v.law!=0&&v.law!=1&&v.law!=2&&v.law!=3)||
         std::max({fabs(v.dx),fabs(v.dy),fabs(v.dz)})>.001||q.size()>=10||
         (!q.empty()&&q.back().when>=v.when)){
         emit(t,"invalid",v.id,p);continue;
      }
      q.push_back(v);emit(t,"queued",v.id,p);
    }
    int result=0;
    if(mode==2 && !q.empty() && q.front().when<=t){
      Order v=q.front();q.pop_front();
      if(v.version!=epoch || v.when!=t || n>=10 || status==1 || t-last<360 ||
          (n && u[19]!=51) || (status==3 && v.law!=3)){
        emit(t,"blocked",v.id,p);
      }else{
        // All external positions are metres. Convert only at the numerical bench boundary.
        double target[]={origin[0],origin[1],origin[2]+v.z};
        if(v.relative){std::copy_n(p,3,target);target[2]+=v.z;}
        double delta[3],corr[]={v.dx,v.dy,v.dz};
        const double drift[]={-.5849043931767661,.3548583591982471,-.021621700439511393};
        const double inverse[][3]={{5.629165374797893,.12013295705131542,-.17399177557737816},
          {.20444289246281355,4.09650199573876,.01424056534859043},
          {-.30040945074997055,.003113263107696571,1.4726615301284798}};
        for(int j=0;j<3;++j)delta[j]=(target[j]-(v.law>=2?p[j]:goal[j]))*1000;
        for(int j=0;j<3;++j){
          step[j]=v.law?0:delta[j];
          if(v.law)for(int h=0;h<3;++h)step[j]+=inverse[j][h]*(delta[h]-drift[h]-1000*corr[h]);
        }
        if(mju_norm3(delta)>5.001 || mju_norm3(step)>10 || mju_dist3(target,p)>.005001){
          emit(t,"outside",v.id,p);
        }else{
          check(t>=0 && mode==2,"mode");
          std::copy_n(target,3,goal);std::copy_n(step,3,cmd);step[3]=1;
          ++n;last=t;peak=0;status=1;emit(t,"submit",v.id,p);result=1;
        }
      }
    }
    double data[]={double(t),double(stamp()),p[0],p[1],p[2],double(epoch),double(n),double(status),peak,double(mode),goal[0],goal[1],goal[2],u[20]};
    auto sent=send(fd,data,sizeof(data),MSG_DONTWAIT|MSG_NOSIGNAL);
    if(sent!=sizeof(data))check(sent<0 && (errno==EAGAIN||errno==EWOULDBLOCK),"event pipe");
    return result;
  }
};
