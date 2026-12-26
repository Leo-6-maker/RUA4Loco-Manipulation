// Read-only, sampled geometry. No clock integration, no actuation.
#include <mujoco/mujoco.h>
#include <array>
#include <vector>
#include <fstream>
#include <cmath>
#include <iostream>
#include <iomanip>
#include <cassert>
struct Pair {
  int a,b,k=-1;
  double margin,best=100,net=100;
};
int main(int argc,char**argv){
  assert(argc==7);
  char error[1024]={};
  auto model=mj_loadXML(argv[1],nullptr,error,sizeof(error));
  assert(model && model->nq==27 && model->ngeom==73 && mj_version()==327);
  auto d=mj_makeData(model);
  std::ifstream pairs(argv[2]),raw(argv[3],std::ios::binary);
  int first=std::stoi(argv[4]);
  std::ofstream out(argv[5]),points(argv[6],std::ios::binary);
  std::vector<Pair> test;
  int a,b;
  double m;
  while(pairs>>a>>b>>m) test.push_back({a,b,-1,m});
  assert(test.size()==403 && first>0);
  const int ee=mj_name2id(model,mjOBJ_SITE,"x5_ee");
  double x[134],closest=100;
  raw.seekg((first-1)*sizeof(x));
  while(raw.read((char*)x,sizeof(x))){
    int k=int(x[0])+1;
    mju_copy(d->qpos,x+6,27);
    mj_fwdPosition(model,d);
    double row[17]={double(k)};
    mju_copy3(row+1,d->site_xpos+3*ee);
    mju_mat2Quat(row+4,d->site_xmat+9*ee);
    mju_copy3(row+8,d->geom_xpos+210);
    mju_copy3(row+11,d->geom_xpos+216);
    row[14]=100;
    for(auto &p:test){
      double lower=mju_dist3(d->geom_xpos+3*p.a,d->geom_xpos+3*p.b)-model->geom_rbound[p.a]-model->geom_rbound[p.b];
      if(p.a!=0 && lower>p.best && lower-p.margin-1e-7>row[14])continue;
      double dist=mj_geomDistance(model,d,p.a,p.b,10,nullptr);
      assert(std::isfinite(dist));
      double net=dist-p.margin-1e-7;
      if(net<row[14]){row[14]=net;row[15]=p.a;row[16]=p.b;}
      if(dist<p.best){p.best=dist;p.net=net;p.k=k;}
    }
    closest=std::min(closest,row[14]);
    points.write((char*)row,sizeof(row));
  }
  out<<"a,b,step,distance_m,charged_m,net_m\n"<<std::setprecision(16);
  for(auto p:test)out<<p.a<<","<<p.b<<","<<p.k<<","<<p.best<<","<<p.margin+1e-7<<","<<p.net<<"\n";
  assert(raw.eof() && closest<100 && out.good() && points.good());
  mj_deleteData(d);
  mj_deleteModel(model);
}
