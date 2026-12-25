// Each tick sends a copy of actual plant sensors to the installed bridge.
// No network, no joint target input except that one bridge via inherited socket.
if(drive==begin-100) start=Timer::now();
if(drive>=begin-100){
  const auto deadline=start+Micros(5000*(drive-begin+100));
  std::this_thread::sleep_until(deadline);
  check(Timer::now()-deadline<Micros(100000),"host backlog");
  if(drive==entry){
    check(dog.episode_length_buf>100,"actor");
    if(epoch){
      check(mode==3,"inactive");
      for(int j=0;j<21;j++){
        const double *r=history[j];
        check(mju_dist3(r,history[20])<=.00015,"C+ tcp");
        for(int i=3;i<9;i++)check(fabs(r[i]-history[20][i])<=.0006,"C+ arm");
        if(j>=10){
          check(r[9]<=.005&&r[10]<=.001&&r[11]<=.005,"C+ rate");
          if(j>10)check(mju_dist3(r,history[j-1])<=.00003,"C+ speed");
        }
      }
      event("Cplus");
    }
    mode=2;
    last=born=now();
    std::fill_n(u,41,0.);
    event("reset_OCS2");
  }
  int n=drive-entry;
  if(n==1002){
    mode=3;
    std::fill_n(u,41,0.);
    for(int j=0;j<6;j++)u[j]=dog.robot_state.motor_state.q[12+j];
    event("HOLD");
  }
  if(mode==3&&n>=1458&&n%2==0){
    double* r=history[(n-1458)/2];
    std::copy_n(xyz,3,r);std::copy_n(s+12,6,r+3);
    r[9]=mju_norm(s+30,6);r[10]=mju_norm3(s+67);r[11]=mju_norm3(s+58);
  }
  if(n==200){low=1;high=0;std::copy_n(xyz,3,b0);event("B");}
  if(n>=200&&n<=1000){
    low=std::min(low,s[66]);high=std::max(high,s[66]);
    check(high-low<=.03&&mju_dist3(b0,xyz)<=.03,"B bounds");
  }
  for(;;){
    double resp[15];
    auto len=recv(sock,resp,sizeof(resp),MSG_DONTWAIT|MSG_TRUNC);
    if(len<0&&(errno==EAGAIN||errno==EWOULDBLOCK))break;
    check(len==sizeof(resp),"supervisor disconnected");
    for(double v:resp)check(std::isfinite(v),"command");
    check(resp[0]>=0,"supervisor stop");
    if(mode==2&&resp[0]==epoch&&resp[1]>=born){
      check(resp[1]>=last&&now()-resp[1]<.1&&resp[2]>u[12],"stale command");
      if(!u[12])event("bridge_applied");
      std::copy_n(resp+3,12,u);u[12]=resp[2];last=resp[1];
    }
  }
  if(mode==2){
    check(now()-last<.1,"command timeout");
    if(!u[12])for(int j=0;j<6;j++)u[j]=dog.robot_state.motor_state.q[12+j];
    ++seq;
  }
  double req[88]={double(epoch),double(n),double(mode),now(),data->time};
  std::copy_n(s,72,req+5);
  std::copy_n(xyz,3,req+77);
  mju_mat2Quat(req+80,rv);
  req[84]=data->qpos[20];req[85]=data->qpos[21];req[86]=u[12];req[87]=seq;
  check(send(sock,req,sizeof(req),MSG_DONTWAIT|MSG_NOSIGNAL)==sizeof(req),"missed sensor packet");
}
double ns=mode==2?(now()-last)*1e9:0;
dog.apply(mode==3?2:mode,u,false);
