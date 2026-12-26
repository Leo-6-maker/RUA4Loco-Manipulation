// Cold integration from recorded controls. Do not read decisions or policy verdicts.
#define R30_LIB
#include "../r30/contact.cpp"
int main(int argc,char**argv){
  assert(argc==2 && mj_version()==327);
  char error[1024]={};
  m=mj_loadXML(argv[1],nullptr,error,1024);
  assert(m && m->nq==27 && m->nv==26 && m->opt.timestep==0.002 && !m->opt.disableflags);
  ee=mj_name2id(m,mjOBJ_SITE,"x5_ee");
  string path;
  cout<<"file,steps,protected,peak_force_Nm"<<endl;
  while(getline(cin,path)){
    auto d=mj_makeData(m);
    mj_forward(m,d);
    ifstream f(path,ios::binary);
    assert(f);
    double x[134],peak=0;
    int k=0,checked=0;
    while(f.read((char*)x,sizeof(x))){
      assert(x[0]==k++ && x[1]==d->time);
      same_state(x+6,d->qpos,27);same_state(x+33,d->qvel,26);
      same_state(x+79,d->sensordata+12,6);same_state(x+85,d->sensordata+30,6);
      same_state(x+91,d->site_xpos+3*ee,3);same_state(x+94,d->site_xmat+9*ee,9);
      if(x[2]>=2){
        assert(contacts(d)==15 && d->sensordata[66]>.15 && d->sensordata[66]<.50);
        ++checked;
      }
      mju_copy(d->ctrl,x+59,20);mj_step(m,d);health(d);
      same_state(x+106,d->actuator_force,20);same_state(x+126,d->qpos+19,8);
      for(int j=12;j<18;++j)peak=max(peak,abs(d->actuator_force[j]));
    }
    assert(f.eof() && !f.gcount());
    cout<<path<<","<<k<<","<<checked<<","<<setprecision(17)<<peak<<endl;
    mj_deleteData(d);
  }
  mj_deleteModel(m);
}
