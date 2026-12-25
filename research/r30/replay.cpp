// Reconstruct suffixes from cold, cloning only integration history on our reader.
// Independently check actual actuator effort, contact, support, TCP and peak sweep.
#define R30_LIB
#include "contact.cpp"
void replay(const string& group,const string& directory){
  ifstream f(directory+"/expected.bin",ios::binary);
  ifstream tasks(directory+"/scenario.json");
  ofstream out(group);
  assert(f&&tasks&&out);
  out<<"id,steps,net_mm,a,b,tcp_mm,tip_step,center_mm,geom,material_upper_mm,delay_steps,delay_status,delay_a,delay_b,delay_gap_mm,delay_tcp_mm,delay_mask\n";
  out<<setprecision(17);
  auto d=mj_makeData(m), c=mj_makeData(m),start=mj_makeData(m);
  mj_forward(m,d);
  double x[134],row[76],origin[3];
  int k=0,idx,h;
  while(cin>>idx>>h){
    while(k<h){
      assert(f.read((char*)x,sizeof(x))&&x[0]==k);
      same_state(d->qpos,x+6,27);
      same_state(d->qvel,x+33,26);
      mju_copy(d->ctrl,x+59,20);
      mj_step(m,d);health(d);
      ++k;
    }
    assert(k==h);
    ifstream file(directory+"/"+to_string(idx)+"/states.bin",ios::binary);
    assert(file);
    mj_copyData(c,m,d);
    int count=0,tpeak=0,geom=-1;
    double peak=0,radius=0,upper=0;
    Closest least;
    auto sample=[&](){
      assert(contacts(c)==15&&c->sensordata[66]>.15&&c->sensordata[66]<.5);
      auto gap=measure(c);
      if(gap.gap<least.gap)least=gap;
      auto tip=c->site_xpos+ee*3;
      if(!count)mju_copy3(origin,tip);
      double travel=mju_dist3(tip,origin);
      if(travel>peak){peak=travel;tpeak=count;}
      for(int j=1;j<m->ngeom;++j)if(m->geom_contype[j]||m->geom_conaffinity[j]){
        double r=mju_dist3(c->geom_xpos+j*3,start->geom_xpos+j*3);
        if(r>radius){radius=r;geom=j;}
        double sum=0;
        for(int z=9*j;z<9*j+9;++z){double v=c->geom_xmat[z]-start->geom_xmat[z];sum+=v*v;}
        upper=max(upper,r+sqrt(.5*sum)*m->geom_rbound[j]);
      }
    };
    mj_copyData(start,m,d);mj_fwdPosition(m,start);
    double first[20];
    while(file.read((char*)row,sizeof(row))){
      same_state(c->site_xpos+3*ee,row+73,3);
      mju_copy(c->ctrl,row+53,20);
      if(!count)mju_copy(first,c->ctrl,20);
      mj_step(m,c);health(c);
      same_state(c->qpos,row,27);
      same_state(c->qvel,row+27,26);
      same_state(c->actuator_force+12,row+65,6);
      sample();
      ++count;
    }
    assert(file.eof()&&!file.gcount());
    if(!count)continue;  // Clipping: no post-step state in the accepted stream.
    mj_fwdPosition(m,c);sample();
    out<<idx<<","<<count<<","<<least.gap*1000<<","<<least.a<<","<<least.b<<","<<peak*1000<<","<<tpeak<<","<<radius*1000<<","<<geom<<","<<upper*1000;
    mj_copyData(c,m,d);
    mju_copy(c->ctrl,first,20);
    for(int step=0;step<=250;++step){
      mj_step(m,c);health(c);
      auto net=measure(c);
      int mask=contacts(c);
      int code=mask<0?1:mask!=15?2:!(c->sensordata[66]>.15&&c->sensordata[66]<.5)?3:net.gap<=0?4:0;
      if(code||step==250){
        out<<","<<step<<","<<code<<","<<net.a<<","<<net.b<<","<<net.gap*1000<<","<<mju_dist3(origin,c->site_xpos+ee*3)*1000<<","<<mask<<"\n";
        break;
      }
    }
    out.flush();
  }
  mj_deleteData(start);mj_deleteData(c);mj_deleteData(d);
  assert(out.good());
}
int main(int argc,char**argv){
  assert(argc==5);
  char error[1024]={};
  m=mj_loadXML(argv[1],nullptr,error,sizeof(error));
  assert(m&&m->nq==27&&m->ngeom==73&&mj_version()==327&&m->nplugin==0);
  ee=mj_name2id(m,mjOBJ_SITE,"x5_ee");assert(ee>=0);
  ifstream pairs(argv[2]);Pair p;
  while(pairs>>p.a>>p.b>>p.margin)forbidden.push_back(p);
  assert(forbidden.size()==403);
  rotate(forbidden.begin(),forbidden.end()-1,forbidden.end());
  replay(argv[3],argv[4]);
  mj_deleteModel(m);
}
