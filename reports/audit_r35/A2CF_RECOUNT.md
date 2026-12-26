# A2-CF 独立复算与评分压力测试

[主审意见](../SYS0_R35_A2_RESULTS.md) · [11 项主动恢复](A2CF_MILESTONES.csv) · [agy 任务书](../../docs/plans/R35A_T1_REVIEWED.md)

取 [结果提交](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/ade9330dd27391d9af9612379387613add78d67a) 的干净独立检出，在该根目录执行。以下复算不启动 MuJoCo，不写实验目录，不修改原账本。第一段只用标准库。第二段需要 NumPy，使用独立临时目录。保留原始 `ade9330d` 输出作为旧评分器回归参照。修订版须另存。

## 公开证据

运行原复算器，再从逐格结果重建。这里核的是导出的里程碑、摘要、逻辑和分母。原始状态字节、事件来源及未导出的前缀无法由摘要恢复。表中 close 和 open 为控制事件时刻，first_window_end 为连续合格窗右端，first_clearance 与 first_low_speed 均为首个阈值帧，claim_slack 是实际声明到 42 秒的余量。所有耗时以秒计，绝对步先减各自分叉步，空白表示未观察到或不适用。

```bash
python3 -I -B research/r35a/a2_cf/verify_a2_cf.py --require-results
python3 -I -B - <<'PY'
import csv, json, math, hashlib, io, statistics
from pathlib import Path
from collections import Counter
d=Path('reports/r35a/a2_cf')
p=Path('research/r35a/a2_cf')
def raw(x):
    return x.read_bytes()
def tab(x):
    return list(csv.DictReader(io.StringIO(raw(x).decode())))
def js(x):
    return json.loads(raw(x))
def sha(b):
    return hashlib.sha256(b).hexdigest()
ep=tab(d/'episodes_a2_cf.csv')
hom=tab(d/'homology_and_parity_audit.csv')
pre=js(d/'prelaunch_homologous_audit.json')['admitted_states_audit']
ev=[json.loads(l) for l in raw(d/'events_a2_cf.jsonl').splitlines()]
m=js(p/'a2_cf_matrix.json')
pair=tab(d/'paired_7state_summary.csv')
screen=tab(Path('reports/r35a/a2_screen/a2_prefix_screen.csv'))
assert len(ep)==len(hom)==len(m["cells"])==25 and len(pair)==len(pre)==7
assert len(ev)==80 and len(screen)==36
assert sha(raw(p/'a2_cf_matrix.json'))=='6d3dd17d15e66d0236afb7ed8874b1be16b3a432dc0fa1918609d691cdf4f3ac'
manifest=js(d/'a2_cf_manifest.json')
lock=js(p/'a2_cf_lock_manifest.json')
assert sha(raw(p/'a2_cf_lock_manifest.json'))==manifest["a2_cf_lock_manifest_sha256"]
assert len(lock["locked_files_sha256"])==17 and len(manifest["files_sha256"])==6
assert all(sha(raw(Path(k)))==v for k,v in lock["locked_files_sha256"].items())
assert all(sha(raw(d/k))==v for k,v in manifest["files_sha256"].items())
preBy={}
for z in pre:
    k=z['candidate_id']
    preBy[k]=z
    h=z["plant_checkpoint_audit"]
    orig=h["v3_block_sha256"]
    der=h["pre_cmd_derived_block_sha256"]
    assert len(orig)==len(der)==11 and set(orig)==set(der)
    assert [key for key in orig if orig[key]!=der[key]]==["plant_exec_and_disturbances"]
    for x,y in ((orig,"v3_all_blocks_sha256"),(der,"pre_cmd_derived_all_blocks_sha256")):
        assert sha(json.dumps(x,sort_keys=True).encode())==h[y]
    r=screen[z['rank']-1]
    assert r["candidate_id"]==k and h["v3_all_blocks_sha256"]==r["plant_all_blocks_sha256"]
    assert z["v3_prefix_sha256"]==r["prefix_sha256"] and z["v3_fsm_snapshot_sha256"]==r["fsm_snapshot_sha256"]
    assert h["exec_buf_idx7_v3_raw"]-1==h["exec_buf_idx7_pre_cmd_derived"]==z["pre_fork_accepted_unique_cids"]
    assert z['at_fork_v3_event']['epoch']==h['exec_buf_epoch']+1 and z['at_fork_v3_event']['event']=='release'
    yaw=z['world_base_yaw_rad']
    x,y=[z['world_obj_xyz'][i]-z['world_base_xyz'][i] for i in (0,1)]
    dx=x*math.cos(yaw)+y*math.sin(yaw)
    dy=y*math.cos(yaw)-x*math.sin(yaw)
    assert abs(dx-z['body_dx_m'])<1e-12 and abs(dy-z['body_dy_m_signed'])<1e-12
    inside=.360<=dx<=.460 and abs(dy)<=.165 and abs(yaw)<=.35
    assert (z["stratum"].endswith("_in"))==inside
    assert z["h1_natural_action"]==("permit_ARM" if inside else "refuse_HOLD")
assert [x["candidate_id"] for x in screen if x["admitted"]=="True"]==list(preBy)
assert len({e["run_id"] for e in ep})==25
D={(e["case_key"],e["branch"]):e for e in ep}
for c,e,h in zip(m['cells'],ep,hom):
    k=e["case_key"]
    z=preBy[k]
    assert c["cell_id"]==e["run_id"]==h["cell_id"] and c["candidate_id"]==k==h["candidate_id"]
    assert c["branch"]==e["branch"]==h["branch"] and c["initial_action"]==e["initial_action"]
    assert c["effective_slot_b_xy"]==json.loads(e["effective_slot_b_xy"])==z["effective_slot_b_xy"]
    assert int(e["fork_k"])==int(e["origin_step"])+5*int(e["fork_tick"])==z["fork_k"]==c["fork_step"]
    assert int(e["origin_step"])==(2300+c["shift"])*5//2
    assert h["prefix_sha256"]==z["v3_prefix_sha256"] and h["fsm_snapshot_sha256"]==z["v3_fsm_snapshot_sha256"]
    assert h["plant_all_blocks_sha256"]==z["plant_checkpoint_audit"]["pre_cmd_derived_all_blocks_sha256"]
    assert all(h[q]=="True" for q in h if q.endswith("_exact") and q!="parity_exact")
    if e["branch"]=="orig_H1":
        assert h["parity_exact"]=="True" and int(h["parity_horizon_steps"])==int(e["last_obs_step"])+1
        if e["initial_action"]=="ARM":
            assert e["evidence_sha256"]==D[k,"ARM"]["evidence_sha256"]
    assert float(e["t_rem_s"])==(4200-c["fork_tick"])*.01
    assert e["integrity_ok"]==e["deadline_compliance_ok"]==e["event_clock_consistent"]=="True"
    assert e["safety_stop"]=="False" and e["tick4199_active_cmds"]==e["tick4200_active_cmds"]=="0"
    es=[x for x in ev if x["run_id"]==e["run_id"]]
    assert es and all(x["sim_step"]==c["origin_step"]+5*x["tick"] and x["evidence_id"]==e["evidence_sha256"][:16] for x in es)
    passes=[x['tick'] for x in es if x["event"]=="verify" and x["reason"]=="pass"]
    assert passes==([int(e["claim_tick"])] if e["claimed_success"]=="True" else [])
    for milestone in ("first_qual_phys","retract_done","whole_body_settled","claim"):
        v=e[milestone+"_abs_step"]
        if v:
            assert abs((int(v)-c["fork_step"])/500-float(e[milestone+"_s_since_fork"]))<1e-10
    if e["at42"]=="True":
        assert int(e["fork_k"])<int(e["close_grip_k"])<=int(e["lift_free_z580_k"])<int(e["open_grip_k"])<int(e['first_qual_phys_abs_step'])<=c["origin_step"]+21000
    good=e["at42"]==e["active_recovery_chain_complete_42"]==e["claim_time_credible"]=="True" and 0<=int(e["claim_tick"])<=4200
    assert str(good)==e["final_credible_delivery_42"]
    assert abs(float(e["post_fork_path_m_unrounded"])-float(D[k,"HOLD"]["post_fork_path_m_unrounded"])-float(e["post_fork_path_minus_hold_m_unrounded"]))<1e-12
for r in pair:
    for b in ("orig_H1","ARM","BASE"):
        e=D.get((r['candidate_id'],b))
        for suffix,key in [("_at42","at42"),("_credible42","final_credible_delivery_42")]:
            assert r[b+suffix]==(e[key] if e else "")
print("25 cells and 14 block commitments checked",Counter(e["wall_s"] for e in ep))
print("phase=final",sum(x["phase"]==next(e["final_phase"] for e in ep if e["run_id"]==x["run_id"]) for x in ev))
acts=[e for e in ep if e["branch"] in ("ARM","BASE")]
assert len(acts)==11
ins=[k for k,z in preBy.items() if z["stratum"].endswith("_in")]
outs=[k for k in preBy if k not in ins]
assert len(ins)==4 and len(outs)==3
print("directed",Counter((x['branch'],x['at42'],x['final_credible_delivery_42'],x['prior_arm_motion_continuation']) for x in acts))
print("censored",[(x["run_id"],(int(x["origin_step"])+21000-int(x["first_qual_phys_abs_step"]))/500) for x in acts if x["at42"]=="True" and x["claimed_success"]=="False"])
print("continuations",sum(x["prior_arm_motion_continuation"]=="True" for x in ep))
print("lags",sorted((int(x["claim_abs_step"])-int(x["first_qual_phys_abs_step"]))/500 for x in acts if x["claim_abs_step"]))
for group,arm in [(ins,'ARM'),(ins,'BASE'),(outs,'BASE')]:
    rows=[D[k,arm] for k in group]
    print(group,arm,[(key,sum(x[key]=="True" for x in rows)) for key in ("at42","final_credible_delivery_42")])
    print([sum(float(x[field]) for x in rows) for field in ("task_path_m","post_fork_path_m_unrounded","post_fork_path_minus_hold_m_unrounded")])
print("delta to close, lift, phys, claim")
for k in ins:
    print(k, [(int(D[k,'BASE'][fld])-int(D[k,'ARM'][fld]))/500 if D[k,'BASE'][fld] and D[k,'ARM'][fld] else None for fld in ("close_grip_k","lift_free_z580_k","first_qual_phys_abs_step","claim_abs_step")])
buf=io.StringIO()
wr=csv.writer(buf,lineterminator="\n")
wr.writerow("run_id,phase_rel,remain_s,close_s,lift_s,open_s,first_window_end_s,first_clearance_s,first_low_speed_s,claim_s,window_to_claim_s,window_to_cutoff_if_unclaimed_s,claim_slack_s,phys42,credible42,continuation,final_phase,task_path_m,path_after_fork_m,extra_vs_hold_m".split(","))
for x in acts:
    z=preBy[x["case_key"]]
    sec=lambda n: format(n/500,".3f")
    lag=lambda key: sec(int(x[key])-z["fork_k"]) if x[key] else ""
    rel=(z["phase"]-z["shift"])%4
    end=z['origin_step']+21000
    t=x["claim_abs_step"]
    h=x["first_qual_phys_abs_step"]
    wr.writerow([x["run_id"],rel,sec(end-z["fork_k"]),*[lag(key) for key in ("close_grip_k","lift_free_z580_k","open_grip_k","first_qual_phys_abs_step","retract_done_abs_step","whole_body_settled_abs_step","claim_abs_step")],sec(int(t)-int(h)) if t else "",sec(end-int(h)) if h and not t else "",sec(end-int(t)) if t else "",x["at42"],x["final_credible_delivery_42"],x["prior_arm_motion_continuation"],x["final_phase"],x["task_path_m"],x["post_fork_path_m_unrounded"],x["post_fork_path_minus_hold_m_unrounded"]])
print("table SHA256",sha(buf.getvalue().encode()))
for budget in range(1080,1200):
    def counts(k):
        return tuple(sum(bool(D[c,b][k]) and int(D[c,b][k])-int(D[c,b]["fork_k"])<=budget*5 for c in ins) for b in ("ARM","BASE"))
    here=(counts("first_qual_phys_abs_step"),counts("claim_abs_step"))
    if budget==1080 or here!=last: print(budget,here)
    last=here
assert sha(buf.getvalue().encode())=="467bba56e0ec05afb8c6aff553d16b10e5c72a0087a1d7380fdcd7d3c112ffaf"
PY
```

## 合成 CPU 反例

取原测试的合成轨迹生成器，原点 5750、phase=shift=0。输出依次为场景、整段完整性、声明证据、截止合规和最终可信交付。只在临时副本上改汇总行，演示文件摘要更新后，语义错误仍可能被接受。

| 合成改动 | 原 v4 结果 | 复审要求 |
|---|---|---|
| 合法阳性 | 通过 | 保留 |
| 声明后物体离位 | 声明真，终验不通过 | 保留因果切片 |
| 4200 拍新增主动命令 | 终验不通过 | 保留 |
| 开爪代次 5 回退至 4，或事件时刻改为 2 s | 仍通过终验 | 以完整命令和当前代次验证，核时钟与解析精度 |
| WALK 在 4199 接收，首个可能的 RL 更新为相对步 21000 | 仍通过终验 | 接收和首次使用分开，无截止内生效证据不得算通过 |
| 去掉开头，只从步 16800 保留 | 仍通过终验 | 检查起点、分叉和必需前缀覆盖 |
| 在抬升期删一帧 | 整体完整性为假，声明仍可信 | 缺失涉及必要链条时标不可判，禁止用断裂区间证明无滑脱 |
| 删除全部重抓抬升帧 | 判为确凿虚假声明 | 无充分证据时记不可判 |
| 只把配对摘要 01 BASE 两项改为真并更新摘要文件哈希 | 旧验证器报告两项 1/3 | 从逐格重建并拒绝矛盾 |

```bash
python3 -I -B - <<'PY'
import sys,tempfile,json,csv,hashlib,shutil
from pathlib import Path
import numpy as np
sys.path[:0]=[str(Path(p).resolve()) for p in ("research/r35a/a2_cf","tests/r35a")]
import scoring_a2_cf as sc
import verify_a2_cf as v
from test_scoring35a_v3 import _write_synth_v3
with tempfile.TemporaryDirectory() as td:
    root=Path(td)
    for probe in ("control","epoch_back","bad_time","late_walk","at4200","no_prefix","gap","missing_lift","after_claim"):
        ev=[(2200,16750,"grip",10,5,0.),(3000,20750,"grip",11,4 if probe=="epoch_back" else 5,.044)]
        if probe=="late_walk": ev.append((4199,26745,"walk",12,5,0.))
        if probe=="at4200": ev.append((4200,26750,"submit",12,5,0.))
        d=_write_synth_v3(root/probe,origin_k=5750,qual_start_rel=15050,events_rows=ev)
        s=np.fromfile(d/"states.bin",dtype="<f8").reshape(-1,64)
        s[16800:20750,59]=3
        s[16950:20750,51]=.615
        s[16800:20750,61]=0
        if probe=="no_prefix": s=s[16800:]
        if probe=="gap": s=np.delete(s,18000,axis=0)
        if probe=="missing_lift": s=np.delete(s,np.s_[16950:20750],axis=0)
        if probe=="after_claim": s[23250:,49]=1.2
        s.tofile(d/"states.bin")
        ph=sc.extract_anonymous_physics_v4(d)
        if probe=="bad_time": ph["events"][-1]["sim_time"]=2.
        r=sc.score_a2_cf_episode_v4(ph,target_slot_xy=[.425,.9],report={"claimed_success":True,"done_tick":3500},
          fork_tick=2000,branch="ARM",initial_action="ARM",phase=0,shift=0,include_v2_v3=False)
        print(probe,r["integrity_ok"],r["claim_evidence_status"],r["deadline_compliance_ok"],r["final_credible_delivery_42"])
    print("first RL relative step",sc.compute_walk_4199_first_rl_rel_step(0,0,5750))
    lm,m=v.verify_a2_cf_lock(Path("."))
    base=Path("reports/r35a/a2_cf")
    out=root/base
    shutil.copytree(base,out)
    q=out/"paired_7state_summary.csv"
    with q.open(encoding="utf-8",newline="") as f: rows=list(csv.DictReader(f))
    assert rows[0]["candidate_id"]=="A2C_01"
    rows[0]["BASE_at42"]=rows[0]["BASE_credible42"]="True"
    with q.open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys(),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    man=out/"a2_cf_manifest.json"
    doc=json.loads(man.read_bytes())
    doc["files_sha256"][q.name]=hashlib.sha256(q.read_bytes()).hexdigest()
    man.write_bytes(json.dumps(doc).encode())
    print("summary only",v.verify_a2_cf_results(root,lm,m))
PY
```

以上输入都是反例夹具。不能据此推断本轮真实出现错代、缺帧或晚发。反过来，已有文件校验通过也不足以证明回合归属与首次使用时刻。
