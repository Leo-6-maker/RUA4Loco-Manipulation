"use strict";
const $=s=>document.getElementById(s), all=q=>[...document.querySelectorAll(q)];
const D=JSON.parse($("raw").textContent), [failure,peer,extra]=D.examples, arms=["S","00","10","01","11"];
const C={good:"#198471",bad:"#bc4a2b",blue:"#2d6da1",ink:"#1c3946",sub:"#5a6f77",grid:"#e3eae8",gold:"#bc8d35"};
const sec=t=>t==null?"NA":(t/1000).toFixed(3), pct=x=>(x*100).toFixed(3).replace(/\.?0+$/,"")||"0";
const code=x=>!x.started?"na":!x.at42?"bad":!x.full_acceptance?"split":"ok";
const verdict=x=>({ok:"安全交付，验收通过",split:"安全交付，验收未通过",bad:"桌碰保护，结算未知",na:"按安全规则停批，未启动"})[code(x)];
function active(x,on){x.setAttribute("aria-pressed",String(!!on))}
function init(id){
 const el=$(id), w=el.clientWidth,h=el.clientHeight,d=Math.min(devicePixelRatio||1,2);
 if(el.width!==Math.round(w*d)||el.height!==Math.round(h*d)){el.width=Math.round(w*d); el.height=Math.round(h*d)}
 const g=el.getContext("2d");g.setTransform(d,0,0,d,0,0);g.clearRect(0,0,w,h);
 g.lineJoin=g.lineCap="round";g.font='12px "Segoe UI","Microsoft YaHei",sans-serif';
 return {el,g,w,h}
}
function text(g,s,x,y,color=C.sub,align="left"){
 g.fillStyle=color;g.textAlign=align;g.textBaseline="middle";g.fillText(s,x,y)
}
function line(g,points,color,b=1,dots=[]){
 if(!points.length)return;g.beginPath();g.setLineDash(dots);
 points.forEach(([x,y],i)=>i?g.lineTo(x,y):g.moveTo(x,y));
 g.strokeStyle=color;g.lineWidth=b;g.stroke();g.setLineDash([])
}
function dot(g,p,r,color,stroke=null){
 g.beginPath();g.arc(p[0],p[1],r,0,2*Math.PI);g.fillStyle=color;g.fill();
 if(stroke){g.strokeStyle=stroke;g.lineWidth=1.15;g.stroke()}
}
function axes(id,dx,dy,xt,yt,ylabel,xlabel){
 const {g,w,h,el}=init(id),left=41,right=w-23,up=26,bottom=h-29;
 const X=x=>left+(x-dx[0])*(right-left)/(dx[1]-dx[0]), Y=y=>bottom-(y-dy[0])*(bottom-up)/(dy[1]-dy[0]);
 for(const y of yt){
   line(g,[[left,Y(y)],[right,Y(y)]],C.grid);text(g,y,left-7,Y(y),C.sub,"right");
 }
 for(const x of xt){text(g,x,X(x),bottom+14,C.sub,"center")}
 text(g,ylabel,1,9,C.ink);text(g,xlabel,right,9,C.sub,"right");
 return {g,X,Y,el,left,right,bottom,up};
}
function table(el,names,rows){
 el.innerHTML="<thead><tr>"+names.map(n=>"<th>"+n+"</th>").join("")+"</tr></thead><tbody>"+rows.map(row=>"<tr>"+row.map(v=>"<td>"+v+"</td>").join("")+"</tr>").join("")+"</tbody>"
}
function selectedRow(x){
 const txt="#"+x.order+" · "+x.block_id+" "+x.template+" · "+x.arm+" / "+x.policy+" + "+x.scheduler+" · "+verdict(x);
 $("readout").textContent=txt+(x.started?" · 重抓 "+x.recoveries+" 次":"");
 all("[data-focus]").forEach(el=>el.removeAttribute("data-focus"));
 $("dot"+x.order).setAttribute("data-focus","")
}
function matrix(){
 const root=$("matrix");
 root.innerHTML="<span>区组</span>"+Array.from({length:32},(_,i)=>"<span>"+(!i||(i+1)%4===0?i+1:"")+"</span>").join("");
 for(const a of arms){
  const rows=D.ledger.filter(x=>x.arm===a),lbl=document.createElement("span");
  lbl.className="armname";lbl.textContent=a+" "+rows[0].policy+"/"+rows[0].scheduler;root.append(lbl);
  for(const x of rows){
   const btn=document.createElement("button");btn.id="dot"+x.order;btn.className=code(x);
   btn.title=x.block_id+" · "+a+" · "+verdict(x);btn.setAttribute("aria-label",btn.title);
   btn.onfocus=btn.onmouseenter=btn.onclick=()=>selectedRow(x);root.append(btn)
  }
 }
 selectedRow(D.ledger[21]);
 table($("credits"),["臂","启动","未启动","42 秒获证 / 分配","交付率取界","可信声明","完整验收","签收","保护"],arms.map(a=>{
   const r=D.ledger.filter(z=>z.arm===a),count=k=>r.filter(z=>z[k]).length;
   const known=k=>r.filter(z=>z[k]!=null).length,verify=k=>count(k)+" / "+known(k);
   return [a+" · "+r[0].policy+" / "+r[0].scheduler,count("started"),32-count("started"),count("at42")+" / 32",
    pct(count("at42")/32)+"% 至 "+pct((32-known("at42")+count("at42"))/32)+"%",verify("credible_claim"),verify("full_acceptance"),verify("caller_received"),count("safety_stop")]
 }));
 const contrasts=["11-S","11-00","11-01","11-10","11-10-01+00"];
 table($("comparisons"),["配对","已知 / 32","胜 / 平 / 负","已知净差","双侧 p","未知结局取界","全范围 ±200"],contrasts.map(key=>{
   const [n,w,t,l,d,[lo,hi],p]=D.compare[key];
   return [key.replaceAll("-"," − "),n+" / 32",w+" / "+t+" / "+l,(d>0?"+":"")+pct(d),p===null?"—":p.toFixed(3),
     pct(lo)+" 至 "+pct(hi),'<div class="whisker"><i style="left:'+(50+lo*25)+'%;width:'+((hi-lo)*25)+'%"></i><b style="left:'+(50+d*25)+'%"></b></div>']
 }))
}
function hero(){
 const {g,X,Y}=axes("hero",[0,154],[510,540],[0,40,80,120,154],[510,520,530,540],"高度 · mm","相对时间 · ms");
 for(const [sample,color] of [[peer,C.good],[failure,C.bad]]){
  const curve=sample.profile.filter(f=>f[0]>=sample.ret&&f[0]<=sample.ret+154).map(f=>[X(f[0]-sample.ret),Y(f[1])]);
  line(g,curve,color,2.6);let end=curve.at(-1);dot(g,end,3.7,color);
  text(g,sample.order===22?"−21.79 mm":"−0.45 mm",end[0]-(sample.order===22?29:7),end[1]+(sample.order===22?-6:15),color,"right")
 }
}
let index=1, t=failure.max_t, alignRet=true, band="full", playing=false, lastTick=0, mode="close", paths=true;
let angle=-.16, elevation=.21,zoom=1;
const other=()=>D.examples[index], now=(s,time=t)=>time+(alignRet?s.ret-failure.ret:0);
function at(s,time){
 let lo=0,hi=s.keyframes.length;
 while(lo<hi){let j=(lo+hi)>>1;if(s.keyframes[j][0]<=time)lo=j+1;else hi=j}
 return Math.max(0,lo-1)
}
const split=vec=>Array.from({length:vec.length/3},(_,i)=>vec.slice(3*i,3*i+3));
const add=(p,v)=>p.map((x,i)=>x+v[i]);
function turn(m,v){return [0,3,6].map(i=>(v[0]*m[i]+v[1]*m[i+1]+v[2]*m[i+2])/1e4)}
const I=[1e4,0,0,0,1e4,0,0,0,1e4];
function scene(id,s){
 const {g,w,h}=init("v"+id), time=now(s),i=at(s,time),f=s.keyframes[i],valid=time>=0&&time<=s.max_t;
 const [ms,base,br,links,tcp,tr,pads,cube,cr,wrist,gap,contact,support,force]=f;
 const label=s.order===22?"#22 · P05 / 01":"#"+s.order+" · "+s.block+" / "+s.arm;
 $("name"+id).innerHTML='<span style="color:'+(s.order===22?"#ffaf93":"#9df3c7")+'">'+label+'</span><small>'+(valid?sec(ms)+" s  ·  k "+(s.origin+ms/2):"无对应记录")+"</small>";
 $("stats"+id).innerHTML="";
 if(!valid){text(g,s.alarm&&time>s.max_t?"37.766 s 保护停止 · 未获得 42 秒末窗":"此时刻没有配对帧",w/2,h/2,"#d5e8f1","center");return}
 const close=mode==="close", top=mode==="top";
 const center=close?[4170,9200,5380]:[1710,4700,3550], sc=zoom*Math.min(w/(close?1930:top?18900:15400),h/(close?1400:top?11000:12000));
 const a=Math.cos(angle),b=Math.sin(angle),c=Math.cos(elevation),d=Math.sin(elevation);
 function P(p){
  const [x,y,z]=p.map((v,i)=>v-center[i]),dx=a*x+b*y,dy=a*y-b*x;
  return [w*.5+dx*sc,h*.52-(z*c+dy*d)*sc,-dy*c+z*d]
 }
 const shapes=[];
 function poly(p,fill,stroke){
  const pts=p.map(P);shapes.push([pts.reduce((sum,v)=>sum+v[2],0)/p.length,()=>{
   g.beginPath();pts.forEach(([x,y],i)=>i?g.lineTo(x,y):g.moveTo(x,y));g.closePath();
   g.fillStyle=fill;g.fill();g.strokeStyle=stroke;g.lineWidth=.85;g.stroke()
  }])
 }
 function box(pos,r,size,colors,stroke){
  const vertices=Array.from({length:8},(_,i)=>add(pos,turn(r,size.map((x,j)=>x*((i>>j)&1?1:-1)))));
  [[0,1,3,2],[0,1,5,4],[2,3,7,6],[0,2,6,4],[1,3,7,5],[4,5,7,6]].forEach((face,i)=>poly(face.map(j=>vertices[j]),colors[i===5?2:i===0?0:1],stroke))
 }
 function profile(p,q,color,b=1,dots=[]){line(g,[P(p),P(q)],color,b,dots)}
 if(!close){
  for(let z=-5000;z<=14500;z+=1000){profile([-5300,z,0],[8500,z,0],"#254653")}
  for(let z=-5000;z<=9000;z+=1000){profile([z,-5100,0],[z,13900,0],"#254653")}
  box([5700,-700,2500],I,[1800,2900,2500],["#103442","#214857","#346071"],"#537d89")
 }
 box([5700,9700,2500],I,[1800,2900,2500],["#1d424b","#1f4b59","#375d66"],"#689593");
 if(!close)box(base,br,[1881,467.5,570],["#536472","#637983","#adbfc6"],"#aec7d0");
 shapes.sort((x,y)=>x[0]-y[0]).forEach(v=>v[1]());shapes.length=0;
 const target=[[3930,8680,5005],[4570,8680,5005],[4570,9320,5005],[3930,9320,5005]];
 line(g,[...target,target[0]].map(P),"#76e8bd",1.7,[4,3]);
 const trail=s.keyframes.slice(close?at(s,Math.max(0,ms-950)):0,i+1);
 if(paths){
  line(g,trail.map(row=>P(row[4])),"#78d6efaf",1.7);
  line(g,trail.map(row=>P(row[7])),"#ffc268bf",1.6,[4,3])
 }
 const chain=split(links);
 line(g,chain.map(P),"#0a1e2a",Math.max(5,sc*340));
 line(g,chain.map(P),"#c9dae0",Math.max(3,sc*265));
 for(const pt of chain.slice(1))dot(g,P(pt),Math.max(3,sc*195),"#708e9b","#e1f3f6");
 const [wa,wb]=split(wrist), rad=D.body.wrist_radius*10*sc;
 profile(wa,wb,gap<1?"#ff8054a8":"#ff947260",Math.max(4,2*rad));profile(wa,wb,"#ffaf96",Math.max(2,sc*40));
 if(close){dot(g,P(wb),rad,"#ff935010","#ffc1a8")}
 const roots=split(pads);
 for(let j=0;j<2;j++){
   const tint=contact&(1<<j)?["#339884","#64caa6","#abf6cb"]:["#607f8f","#93aebb","#d9ecf1"];
   const join=add(tcp,turn(tr,[-330,0,0]));
   profile(wb,join,"#a6becb",Math.max(1,sc*50));profile(join,roots[j],"#a6becb",Math.max(1,sc*42));
   box(roots[j],tr,D.body.pads[j],tint,"#cbe0e7")
 }
 box(cube,cr,[180,180,220],["#a86e24","#d58b34","#ffce78"],"#ffdda8");
 shapes.sort((x,y)=>x[0]-y[0]).forEach(v=>v[1]());
 const arrow=add(cube,turn(cr,[0,0,270]));profile(cube,arrow,"#714820",2.3);dot(g,P(arrow),2.7,"#fff0b6");
 dot(g,P(tcp),4.2,"#78d6ef","#092331");
 if(close){
  const ll=P([3900,9000,5000]);text(g,"B 桌面 · 500 mm",Math.min(w-115,Math.max(10,ll[0]-6)),Math.min(h-13,ll[1]+28),"#c2e4df");
  const wt=P(wb);
  if(wt[0]>0&&wt[0]<w&&wt[1]>0&&wt[1]<h){
   const ex=Math.max(40,Math.min(w-110,wt[0]-50)),ey=Math.max(17,wt[1]-rad-26);
   line(g,[wt,[ex,ey+8]],"#ffc1a8",.9);text(g,"腕端",ex,ey,"#ffc1a8","center")
  }
 }else{
  for(const [q,name] of [[[5800,-700,5580],"A"],[[5800,9700,5580],"B"]]){const [x,y]=P(q);text(g,name,x,y,"#c2e8df","center")}
 }
 const length=close?20:200;
 line(g,[[14,h-21],[14+sc*10*length,h-21]],"#c8dce2",2);
 text(g,length+" mm",14,h-9,"#a8c3cc");
 if(ms===s.max_t&&s.alarm)text(g,"最后有记录的姿态",w-12,14,"#ffb598","right");
 const values=[["TCP 高度",(tcp[2]/10).toFixed(1)+" mm"],["腕部净空",gap.toFixed(2)+" mm"],["指垫合力",force.toFixed(2)+" N"],["B 桌支撑",support&4?"有":"无"]];
 $("stats"+id).innerHTML=values.map(([k,v])=>"<span><label>"+k+"</label>"+v+"</span>").join("")
}

function scrub(time){
 const end=alignRet?failure.max_t:other().max_t;
 $("time").max=end;
 t=Math.max(0,Math.min(end,2*Math.round(time/2)));
 $("time").value=t;$("stamp").value=sec(t)+" s";
 scene(0,failure);scene(1,other());bands();
 const offset=t-failure.ret;
 $("align").textContent=alignRet?"相对撤臂 "+(offset>=0?"+":"")+offset+" ms":"第 22 格时钟 · 双侧同步";
 all("#events button").forEach(b=>active(b,+b.value===t));
 $("annotation").textContent=t>failure.max_t?"左侧已停。右侧继续显示原件中真实记录的姿态，末个物理采样时刻为 41.998 s。":t>=failure.max_t?"第 22 格数据止于 37.764 s。37.766 s 的桌碰报警有事件记录，没有对应姿态。":t>=failure.ret?"第 22 格撤臂参考由 353.75 mm 升至 464.47 mm，仍低于此段起点 TCP。":t>=37250?"末次放手时已存在较大的参考落后。夹爪松开后，高度仍在下降。":t>=35820?"第六次下降的写前复查已能估出负余量。第七次复查时六条在先活动 ID 均已可见。":t>=29800?"第 22 格在第六次重抓下降后仍有 10.58 mm 残差。放置阶段再连续下发八次下降。":t>=22800?"首次放手后受到 128 ms 扰动。双臂均出现被动回触，物体最终姿态不同。":"时间轴以第 22 格为主。比较首次抓取或外力时，建议按任务时间对齐。";
}
function bands(){
 const {g,w,h,el}=init("bands"), x0=w<500?84:106,x1=w-24;
 let lo=0,hi=42000;
 if(band==="on"){lo=22600;hi=23200}
 if(band==="off"){lo=37100;hi=37800}
 const X=u=>x0+(u-lo)*(x1-x0)/(hi-lo);
 const labels=["双垫接触","任一垫","B 桌支撑","外力"], colors=[C.blue,"#72aac0",C.good,"#cd8329"];
 [failure,other()].forEach((s,row)=>{
   const offset=now(s,0);
   for(let j=0;j<4;j++){
    const y=13+row*94+j*19;
    text(g,(j===0?"#"+s.order+" ":"")+labels[j],x0-8,y+6,C.sub,"right");
    g.fillStyle="#dce2e5";g.fillRect(x0,y,x1-x0,12);
    let a=Math.max(lo,-offset),b=Math.min(hi,s.max_t+2-offset);
    if(b>a){g.fillStyle="#f2f5f5";g.fillRect(X(a),y,X(b)-X(a),12)}
    for(const [start,end] of s.bands[j]){
     a=Math.max(lo,start-offset);b=Math.min(hi,end-offset);
     if(b>a){g.fillStyle=colors[j];g.fillRect(X(a),y,Math.max(.8,X(b)-X(a)),12)}
    }
   }
 });
 const n=w<530?3:6;
 for(let j=0;j<=n;j++){
   let v=lo+j*(hi-lo)/n;
   text(g, (v/1000).toFixed(band==="full"?0:2)+"s",X(v),h-15,C.sub,"center")
 }
 if(t>=lo&&t<=hi)line(g,[[X(t),3],[X(t),h-34]],C.bad,1.9);
 el.onclick=e=>{pause();scrub(lo+(e.offsetX-x0)*(hi-lo)/(x1-x0))}
}
function camera(target){
 mode=target;zoom=1;
 angle=mode==="wide"?-1.03:mode==="top"?-Math.PI/2:-.16;
 elevation=mode==="wide"?.6:mode==="top"?1.5:.21;
 active($("closeup"),target==="close");active($("overhead"),target==="top");active($("wide"),target==="wide");
 if(!$("replay").hidden)scrub(t)
}
function pause(){playing=false;$("play").textContent="▶ 播放"}
function advance(nowMs){
 if(!playing)return;
 const inc=Math.max(0,Math.min(nowMs-lastTick,80))*Number($("speed").value);
 if(inc>=1.7){scrub(t+inc);lastTick=nowMs}
 if(t>=(alignRet?failure.max_t:other().max_t))pause();else requestAnimationFrame(advance)
}
function jump(value){
 pause();const end=value>=32500;
 alignRet=end;band=end?"off":value>20500&&value<24500?"on":"full";
 camera(value<18000?"wide":"close");
 if(value>24500&&value<32800)zoom=.70;
 if(value<37100&&band==="off")band="full";
 setBand(band);setSync(alignRet);scrub(value)
}
function setBand(id){
 band=id;
 [["fullBand","full"],["onBand","on"],["offBand","off"]].forEach(([name,x])=>active($(name),x===id))
}
function setSync(flag){alignRet=flag;active($("syncTask"),!flag);active($("syncRet"),flag)}
function wire(){
 $("events").replaceChildren();
 for(const [label,time] of Object.entries(failure.milestones)){
  const b=document.createElement("button");b.textContent=label;b.value=time;b.onclick=()=>jump(time);$("events").appendChild(b)
 }
 const q=document.createElement("button");q.textContent="对照臂 42 秒末窗";q.value=41998;
 q.onclick=()=>{pause();setSync(false);setBand("full");camera("wide");scrub(other().max_t)};$("events").appendChild(q);
 $("peer").onchange=()=>{index=+$("peer").value;scrub(t)};
 $("syncTask").onclick=()=>{setSync(false);scrub(t)};
 $("syncRet").onclick=()=>{setSync(true);scrub(t)};
 $("reset").onclick=()=>camera(mode);
 $("trails").onclick=()=>{paths=!paths;active($("trails"),paths);scrub(t)};
 $("wide").onclick=()=>camera("wide");$("overhead").onclick=()=>camera("top");$("closeup").onclick=()=>camera("close");
 $("fullBand").onclick=()=>{setBand("full");scrub(t)};
 $("onBand").onclick=()=>jump(failure.milestones["回触"]);
 $("offBand").onclick=()=>jump(failure.ret);
 $("time").oninput=e=>{pause();const u=+e.target.value;if(u<18000&&mode==="close")camera("wide");setBand("full");scrub(u)};
 $("prev").onclick=()=>{pause();let s=t>failure.max_t?other():failure,i=at(s,t);scrub(s.keyframes[Math.max(0,i-(s.keyframes[i][0]===t?1:0))][0])};
 $("next").onclick=()=>{pause();let s=!alignRet&&t>=failure.max_t?other():failure,i=at(s,t);scrub(s.keyframes[Math.min(i+1,s.keyframes.length-1)][0])};
 $("play").onclick=()=>{
   if(playing){pause();return}
   if(t>=(alignRet?failure.max_t:other().max_t)){jump(37260)}
   playing=true;$("play").textContent="Ⅱ 暂停";lastTick=performance.now();requestAnimationFrame(advance)
 };
 for(const id of ["v0","v1"]){
  const c=$(id);let down;
  c.onpointerdown=e=>{down=[e.clientX,e.clientY,angle,elevation];c.setPointerCapture(e.pointerId)};
  c.onpointermove=e=>{if(!down)return;angle=down[2]+(e.clientX-down[0])*.009;elevation=Math.min(1.55,Math.max(.015,down[3]+(e.clientY-down[1])*.008));scrub(t)};
  c.onpointerup=c.onpointercancel=c.onlostpointercapture=()=>down=null;
  c.onwheel=e=>{e.preventDefault();zoom=Math.max(.24,Math.min(4,zoom*Math.exp(-e.deltaY*.001)));scrub(t)};
  c.onkeydown=e=>{
   const dir={ArrowLeft:-1,ArrowRight:1,ArrowUp:.2,ArrowDown:-.2}[e.key];
   if(!dir)return;e.preventDefault();
   if(Math.abs(dir)===1)angle+=dir*.12;else elevation=Math.max(.015,Math.min(1.55,elevation+dir));scrub(t)
  }
 }
 document.addEventListener("visibilitychange",()=>{if(document.hidden)pause()})
}
function plotProfiles(){
 const s=D.examples[+$("profilePick").value];
 const lo=Math.floor(s.profile[0][0]/1000),hi=42;
 let grid=Array.from({length:hi-lo+1},(_,i)=>lo+i).filter(v=>!(v%2));
 let {g,X,Y}=axes("height",[lo,hi],[330,650],grid,[350,400,450,500,550,600,650],"世界高度 · mm","任务秒");
 if(s.alarm){g.fillStyle="#e7eeef";g.fillRect(X(37.766),Y(650),X(42)-X(37.766),Y(330)-Y(650));text(g,"缺测",X(39.8),Y(460),C.sub,"center")}
 line(g,[[X(lo),Y(500)],[X(hi),Y(500)]],"#739194",1,[4,2]);
 for(const [rows,j,c] of [[s.reference,1,C.bad],[s.profile,2,C.good],[s.profile,1,C.blue]]){
   line(g,rows.map(r=>[X(r[0]/1000),Y(r[j])]),c,2.1)
 }
 line(g,[[X(s.ret/1000),Y(650)],[X(s.ret/1000),Y(330)]],C.ink,1,[3,4]);
 text(g,"撤臂",X(s.ret/1000)+9,Y(338),C.ink);
 const p=D.places.find(p=>+p.order===s.order&&+p.attempt===2);
 $("profileNote").textContent="末段 "+p.descents+" 次下降。撤臂起点实测 "+(+p.tcp_rx_z_mm).toFixed(2)+" mm，目标终点 "+(+p.retract_to_mm).toFixed(2)+" mm。图中参考只显示截至已存状态的结点，虚线为撤臂绑定时刻。";
 const samples=[failure,peer];
 const peak=Math.ceil(Math.max(...samples.flatMap(s=>s.force.map(v=>v[1]))));
 const ax=axes("forces",[-20,218],[0,peak],[-20,40,100,160,218],[0,peak/4,peak/2,3*peak/4,peak],"法向力 · N","相对外力开始 · ms");
 ax.g.fillStyle="#fae6c57d";ax.g.fillRect(ax.X(0),ax.up,ax.X(128)-ax.X(0),ax.bottom-ax.up);
 for(const [i,r] of samples.entries()){
  const color=i===0?C.bad:C.good;
  line(ax.g,r.force.map(v=>[ax.X(v[0]-r.milestones["外力开始"]),ax.Y(v[1])]),color,1.9)
 }
}

let historyView=false;
function scatter(){
 const points=historyView?D.prior:D.places.map(r=>[+r.up_target_margin_mm,+r.wrist_min_before_next_mm,r.order==="22"&&r.attempt==="2","#"+r.order+" · "+r.block_id+" / "+r.arm+" · 第 "+r.attempt+" 次"]);
 const min=historyView?-140:-80,max=historyView?Math.ceil(Math.max(...points.map(r=>r[0]))/20)*20:60;
 const top=10*Math.ceil((Math.max(...points.map(r=>r[1]))+1)/10);
 const grid=Array.from({length:Math.floor((max-min)/20)+1},(_,i)=>min+i*20);
 const {g,X,Y,el,bottom,up}=axes("scatter",[min,max],[0,top],grid.filter((x,i)=>x===0||i%($("scatter").clientWidth<640?3:2)===0),Array.from({length:6},(_,i)=>i*top/5),"腕部最小间距 · mm","终点余量 · mm");
 g.fillStyle="#faebe66a";g.fillRect(X(min),up,X(0)-X(min),bottom-up);
 line(g,[[X(0),up],[X(0),bottom]],"#aa9788",1.5,[4,3]);
 const marked=points.find(r=>r[2]);
 for(const [x,y,v] of points){
   dot(g,[X(x),Y(y)],v?5.6:historyView?2.7:4.3,v?C.bad:x<0?"#c28928bf":"#16826bab",v?C.ink:null)
 }
 const [x,y]=marked;
 text(g,"桌碰保护",X(x)+9,Y(y)-13,C.bad);
 function describe(q){$("point").textContent=q[3]+"　终点余量 "+q[0].toFixed(2)+" mm　腕部最小间距 "+q[1].toFixed(2)+" mm　"+(q[2]?"下一动作前保护":"本段无桌碰保护")}
 describe(marked);
 el.onpointermove=el.onclick=e=>{
   const a=points.map(v=>[Math.hypot(X(v[0])-e.offsetX,Y(v[1])-e.offsetY),v]).sort((l,r)=>l[0]-r[0])[0];
   if(a[0]<32)describe(a[1])
 };
 active($("pilot"),!historyView);active($("prior"),historyView);
 $("scatterNote").textContent=historyView?"R34 原件 404 条与 R35 原件 48 条，仅作旧档反例。52 次向上指令的终点仍偏低，1 次在下一动作前触发桌碰保护。技能、任务和时序不同，不能并入 J1 统计。":"唯一负向余量出现在第 22 格第二次撤臂。每个点代表放置段，多个点可来自同一任务，无法当作独立样本。"
}
function early(){
 const preview=t=>{show("replay");jump(t);setSync(false);scrub(t)};
 const wrap=$("downsteps"),rows=failure.checks;
 let inspect=()=>{};
 rows.forEach(([cid,time,n,dz,m,prior],i)=>{
  const b=document.createElement("button");b.className=m<0?"down":"";
  b.innerHTML="<span>"+cid+"</span><i></i><span>"+m.toFixed(1)+"</span>";
  const bar=b.querySelector("i"),amp=Math.abs(m)*.52;
  bar.style.height=amp+"%";bar.style.top=(m<0?58:58-amp)+"%";
  b.setAttribute("aria-label","指令 "+cid+"，余量估计 "+m.toFixed(2)+" 毫米");
  b.onclick=()=>{
    all("#downsteps button").forEach(x=>active(x,x===b));
    $("proofrow").textContent=sec(time)+" s  ·  "+n+" 个先前活动 ID 已可见  ·  此次 Δz "+dz.toFixed(2)+" mm  ·  计入拟发指令后余量 "+m.toFixed(2)+" mm"+(prior===null?"":"，发出前 "+prior.toFixed(2)+" mm");
    $("toAlarm").textContent=sec(37766-time)+" s";$("toFrame").onclick=()=>preview(time)
  };
  if(time===failure.milestones["余量首负"])inspect=b.onclick;
  wrap.append(b)
 });
 inspect();
 table($("upcheck"),["指令","任务阶段","绑定时刻","终点相对 TCP","154 ms 内 Δz","观察时长","末帧 Δz"],
 D.reversals.map(x=>['<button data-bind="'+x.bind_ms+'">'+x.cid+' ↗</button>',+x.pads===3?"重抓抬升":"开爪撤臂",sec(x.bind_ms)+" s",(+x.target_margin_mm).toFixed(2)+" mm",(+x.delta_154ms_mm).toFixed(2)+" mm",x.before_next_ms+" ms",(+x.dz_before_next_mm).toFixed(2)+" mm"]));
 all("[data-bind]").forEach(x=>x.onclick=()=>preview(+x.dataset.bind))
}
function methods(){
 const names=["全部提议","所有已发","已发且活动 ID 可见"];
 table($("signals"),["累计口径","判为负向","命中负向终点","误报正向终点","问题格"],["proposed","sent","proxy"].map((id,i)=>{
  const negative=D.places.filter(q=>+q[id+"_margin_mm"]<0), ok=negative.filter(q=>+q.up_target_margin_mm<0);
  return [names[i],negative.length,ok.length,negative.length-ok.length,negative.map(x=>"#"+x.order).join("  ")]
 }));
 const wrapper=$("r1vis"),desc=document.createElement("p");desc.id="votetext";
 for(const arm of arms){
  const div=document.createElement("div");div.innerHTML="<span>"+arm+" / "+D.ledger.find(x=>x.arm===arm).scheduler+"</span>";
  for(const x of D.r1.filter(x=>x.arm===arm)){
   const b=document.createElement("button");b.className=x.state==="withdrawn"?"split":x.rx==="busy"?"bad":"ok";
   b.textContent=x.check;
   b.title="#"+x.order+" · "+x.phase+" · 提议 "+x.propose+" 拍，复核 "+x.check+" 拍 · "+x.r1+" · "+(x.rx==="NA"?"已撤回":x.rx+" · 接收 "+x.rx_tick+" 拍");
   b.onfocus=b.onmouseenter=b.onclick=()=>desc.textContent=b.title;div.appendChild(b)
  }
  wrapper.append(div)
 }
 wrapper.append(desc);desc.textContent="每个色块是一次分歧，数字为写前复核拍。点选可查提议与接收。";
 $("prior").onclick=()=>{historyView=true;scatter()};$("pilot").onclick=()=>{historyView=false;scatter()};
 $("profilePick").onchange=plotProfiles
}
let visibleRows=[];
function ledger(){
 const needle=$("search").value.trim().toUpperCase(), arm=$("arm").value;
 visibleRows=D.ledger.filter(r=>
  ({all:true,run:r.started,na:!r.started,review:r.started&&!r.full_acceptance})[$("scope").value]&&
  (arm==="all"||arm===r.arm)&&(r.block_id+" "+r.template+" #"+r.order).includes(needle));
 function yes(flag){return flag==null?"NA":flag?"是":"否"}
 table($("details"),["序号","区组","臂","模板","XR ms","启动","抓持 s","抬升 s","携物 s","稳定至末 s","交付","声明","验收","签收","重抓","拒包","撤回","底盘 m"],
  visibleRows.map(x=>[x.order,x.block_id,x.arm,x.template,x.xr_added_ms,x.started?"已跑":"未启动",
    sec(x.grasp_ms),sec(x.lift_ms),sec(x.carry_ms),sec(x.stable_through_42_from_end_ms),x.safety_stop?"保护":yes(x.at42),
    yes(x.credible_claim),yes(x.full_acceptance),yes(x.caller_received),x.recoveries??"NA",x.busy??"NA",x.withdrawn??"NA",x.path_m?.toFixed(3)??"NA"]));
 for(const td of all("#details td")){
  td.className=({是:"good",否:"error",保护:"error",NA:"null",未启动:"null"})[td.innerText]||""
 }
 $("count").textContent=visibleRows.length+" 格 · 启动 "+visibleRows.filter(x=>x.started).length+" · 安全交付 "+visibleRows.filter(x=>x.at42).length;
 $("download").disabled=!visibleRows.length
}
function save(){
 if(!visibleRows.length)return;
 const keys=Object.keys(visibleRows[0]);
 const body=[keys.join(","),...visibleRows.map(r=>keys.map(k=>JSON.stringify(r[k]??"NA")).join(","))].join("\r\n");
 const a=document.createElement("a");a.href=URL.createObjectURL(new Blob(["\uFEFF"+body],{type:"text/csv;charset=utf-8"}));a.download="R36-visible-rows.csv";a.click();
 setTimeout(()=>URL.revokeObjectURL(a.href),1600)
}
function render(){
 if(!$("overview").hidden)hero();
 if(!$("replay").hidden)scrub(t);
 if(!$("mechanism").hidden){plotProfiles();scatter()}
}
function show(id){
 pause();
 for(const v of all("main>section"))v.hidden=v.id!==id;
 for(const b of all("nav button"))active(b,b.dataset.view===id);
 if(id==="ledger")ledger();
 scrollTo(0,0);render()
}
for(const b of all("[data-view],[data-jump]"))b.onclick=()=>show(b.dataset.view||b.dataset.jump);
$("arm").onchange=$("scope").onchange=$("search").oninput=ledger;$("download").onclick=save;
matrix();wire();methods();early();setBand("off");setSync(true);
window.addEventListener("resize",render);
window.addEventListener("beforeprint",render);
show("overview");
