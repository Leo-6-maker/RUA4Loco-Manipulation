# RUA for Loco-Manipulation · 完整技术审计与研究地图 (`PROJECT_AUDIT.md`)

> 审计基准：2026-12-25 · 独立研究分支 `research/sys0-r32-harness-science`（基于已核验封存 R31 提交 `2bc203bbe0cd4c9bfd42a45688314642114b73f5`）
> 审计原则：全部以本机真实源码、Git 锚点、二进制散列、测试输出与 2 ms 物理记录为依据；无实证连线均明确标出。

---

## 1. 一页结论（Executive Summary）

1. **当前系统实际跑通的最高物理闭环链有两条，均不经过通用核心 `src/rua/harness/runtime.py`**：
   - **链 A（隔离数值副本，R26/R27/R31 主实验链）**：独立脚本控制器（`research/r31/controller.py` / `research/r27/script27.py`，可选经 `research/r27/xr27.py` 走真实 XR `Server → IPC → Gateway → RAP → Endpoint`）→ Unix `SOCK_SEQPACKET` → 链接冻结 OCS2/WBC/RL 库的无头 C++ 物理副本 `testbed`（`plant.cpp` + `solver.cpp` + `WbcBridgeCore.cpp.o` + MuJoCo 3.2.7 `2 ms` + `BENCH/go2_x5.xml`）。R31 在该链取得 144 完成 + 7 求解超时、2,259,000 步独立复算通过。
   - **链 B（安装版 ROS 参考管理器驱动隔离物理副本，R28/R29/R31 迁移链）**：`installed31.py → series29.py → ros29.py` → 安装版 ROS2 节点 `go2_x5_planning.ee_trajectory_node.EETrajectoryManager`（`/go2_x5/ee/trajectory_json` → `/mobile_manipulator_mpc_target`）→ 安装版 `go2_x5_ocs2_node`（冻结 OCS2 DDP + `WbcBridgeCore`）→ 隔离 MuJoCo 物理消费者（无真机/无原生执行器写权）。R31 在该链取得 **0/10 干净完成**。
   - **通用核心 `src/rua/harness/runtime.py`** 目前仅被 `E001`（Mock）、`E002`/`E005`（简化小车机械臂 MuJoCo）及单元测试调用，**尚未**接入 Go2-X5 闭环实验。
2. **R31 独立复算全部吻合**：直接在 Windows 封存目录运行标准库 `SYS0-R31/check_export.py` 通过 **2,159 个归档成员校验**，复核 144 条完整记录、7 条求解保护超时、2,259,000 步物理轨迹、298 次真实绑定、74 条干净局部链。主确认组 `F/V/R/K` 分别为 `4/4/10/11`（各 12 次）；`R` 与 `K` 唯一分歧 `p01_R` 确为首次意图前 5 进程并发争用导致的 100 ms `overdue solve` 中断；独立追加组 `R` 与纯时间表 `T` 同为 `6/6`（确定性等待漂移导致的退化/天花板效应）。
3. **安装版 ROS 管理器 R31 `0/10` 失败的精确根因与代数守恒定理**：
   - 10 例失败并非同一原因：`cal2/fit1`（2/10）在 `n=1000` 入口前已因静态 14D 锚偏 `|old_0 - xyz_0| = 10.18/10.32 mm > 10.00 mm` 被拒；`ros1/ros2/cal1/arc0`（4/10）首段未达 `0.50 mm`（`0.70–1.53 mm`）在前驱门控阻断；`fit2/fit3`（2/10）首段达标（`0.222/0.227 mm`），但第二段理想终点距实测 TCP `xyz_1` 达 **`12.74/13.11 mm > 10.00 mm`** 被球面几何约束拒收；`arc2/arc3`（2/10）经各向同性径向投影压缩至 `9.80 mm` 球面获准进入驱动，却将 Z 向参考步幅腰斩（`-4.44 → -2.16 mm`），实测仅降 `-1.62/-1.72 mm` 导致第二段误差 `1.606/1.463 mm`。
   - **关键反例/代数发现**：在固定姿态、两段单步线性稳态假设下，第二段相对 `xyz_1` 的终点满足 $\text{ref}_2 - \text{xyz}_1 = (\text{old}_0 - \text{xyz}_0) + J^{-1}(p_2 - p_0 - 2\cdot\text{drift} - b_1 - b_2) - (p_1 - p_0) + J^{-1}e_2 - e_1$，**首段参考 `step_1` 代数抵消**！即使在 `0.50 mm` 容差球内求全局最优极小极大解（Minimax QP），`fit2` 理论最优稳态误差仍达 **`0.517 mm`**、`fit3` 达 **`0.639 mm`**（超过 `0.500 mm` 门限且无动态纹波裕量）。**仅靠固定姿态两段单步预留参考空间无法可靠越过 10 mm 球面壁垒**；必须在 R32 中实测对比：(a) 固定姿态雅可比加权 QP（验证下界）、(b) 合法微偏航联合预留（不放宽 10 mm 球面，显式报告姿态代价）与 (c) 零姿态变化两子步联合反向轨迹。
4. **为什么需要突破 R31 的确定性等待漂移范式**：在无外部扰动的站立 `+5 → +2 mm` 任务中，残差几乎是等待时长的确定性单调函数，故 `R` 与 `T(wait)` 难以区分；为真正回答核心科学问题（Execution Harness 能否在冻结控制器下显著提升物理任务执行、故障恢复与连续交接能力），R32 同时开展：(i) 安装版 ROS 管理器 `P × S` 联合规划与信息对照、(ii) 真实 XR-Harness 托管 `X`（直连 vs 托管）物理配对、以及 (iii) 冻结 Go2-X5 上的 **3D 非确定性物理扰动连续交接（Suite 1）** 与 **真实双指接触桌面抓放（Suite 2）** 全量 9 臂对照与单因子消融。

---

## 2. 仓库、工作树、构建与环境地图

| 实体 | 本机真实路径 | 分支 / 锚点 SHA | 角色与边界 |
|---|---|---|---|
| Windows 成果目录 | `D:\Users\NUS-courses\rua for loco-manipulation\` | 非 Git 仓库；含 `E003-R1..SYS0-R31` 与 `XR-RUA-System0-Review` | 精选交付归档与只读复算入口（不覆盖旧目录） |
| R31 封存工作树 | `/home/leon/projects/rua-sys0-r31-science` | `research/sys0-r31-science-first` · `2bc203bbe0cd4c9bfd42a45688314642114b73f5` | 已封存（`/home/leon/.cache/rua-r31/closed`），只读保留 |
| R30 封存工作树 | `/home/leon/projects/rua-sys0-r30-stop` | `research/sys0-r30-stop-reach` · `6c6261a016cd931c5cc8c0c577240e5108b0036a` | 停止边界、403 对条件净空与调度支线，只读保留 |
| R28/R29 工作树 | `/home/leon/projects/rua-sys0-r28-owner` / `rua-sys0-r29-goal` | `4fe6c29e...` / `1ce15039...` | 安装版唯一所有者、14D 静态绑定与 `ros29.py` 基线 |
| R27 工作树 | `/home/leon/projects/rua-sys0-r27-session` | `research/sys0-r27-session-aware-rua` · `b08f7c3c...` | 含冻结 `rig/build/testbed` 与 `xr27.py` XR 托管入口 |
| R18 工作树 | `/home/leon/projects/rua-sys0-r18-xr` | `research/sys0-r18-xr-skill-handoffs` · `82427b22d5b163bd615b8e268373eb3a2ddbac8a` | XR 托管撤销/旧包重绑与影子判决 `XA/XB/XC/XD` |
| **当前 R32 工作树** | `/home/leon/projects/rua-sys0-r32-harness` | `research/sys0-r32-harness-science`（基于 `2bc203b`） | 本轮独立研究代码、新实验输出与 `SYS0-R32` 交付 |
| 冻结原生控制器栈 | `/home/leon/projects/wbc_mujoco_minimal` | 冻结只读（`WbcBridgeCore.cpp.o`、`go2_x5_ocs2_node`、`rl_sar`、`N1_s29_175632/policy.pt`、`ee_trajectory_node.py`） | 严禁修改任何控制器参数、权重、代价或源码 |
| 冻结 OCS2 配置文件 | `/home/leon/.cache/rua-e003-r2/share/go2_x5_ocs2/config/task_floating.info` | 冻结只读（`manipulatorModelType=3`, `muPosition=10`, `muOrientation=5`, `mpcDesiredFrequency=100`） | 浮动安装座 OCS2 DDP 配置，配套 `arx5_ac1_floating.urdf` |
| 冻结 BENCH 物理模型 | `/home/leon/projects/rua-native-sys0/outputs/SYS0/bench/20261221T121836.539464Z_696f35ec/` | `go2_x5.xml` (`nq=27, nv=26, nu=20`, 含可动双指 `left_drive`/`right_drive`) | MuJoCo 3.2.7 `dt=0.002 s`, Euler 积分 |
| 上游 XR-Harness 缓存 | `/home/leon/.cache/rua-r18-v2/xr` + `xrenv` (Py 3.12.3, `grpcio`) | 历史固定版本 `6865484ca739228f814a6a1485e0d66db23846c5`（含 `rap-runtime` 与 `xr-cerebellum`） | 经 proto descriptor SHA256 核验；隔离运行，无外网/真机 |

- **运行环境**：Windows 11 + WSL2 `Ubuntu-24.04`（8 CPU cores, 19 GiB RAM）；本方锁定环境 `.venv`（CPython 3.11.18, `mujoco==3.2.7`, `numpy==2.2.6`, `pydantic==2.14.4`, `pytest==9.2.0`, `ruff==0.17.8`）；ROS2 Jazzy（`/opt/ros/jazzy` + `wbc_mujoco_minimal/install`）；XR 独立环境 `/home/leon/.cache/rua-r18-v2/xrenv`（CPython 3.12.3, `grpcio`, `pytest`）；无头 EGL GPU 渲染已验证可用（`MUJOCO_GL=egl`）。

---

## 3. 系统架构与两条真实调用链

```mermaid
flowchart TB
    subgraph TODAY_A["今天已跑通链 A：隔离数值副本 (R27/R31 & R32 testbed32)"]
      S1["脚本 Agent / R31 controller.py / R32 harness_s1,s2"] -->|"直连 (AF_UNIX SEQPACKET)"| P1["testbed / testbed32 (C++ 进程)"]
      S1 -.->|"可选 XR 托管 (xr27.py / xr32.py)"| X1["XR Server → IPC → Gateway → RAP Runtime → Endpoint(submit_skill)"]
      X1 -.->|"gRPC 127.0.0.1"| P1
      P1 --> M1["冻结 OCS2 DDP + WbcBridgeCore.cpp.o (100Hz)"]
      P1 --> RL1["冻结 RL 站立策略 N1_s29_175632 (50Hz) + PD (200Hz)"]
      M1 --> MJ1["MuJoCo 3.2.7 mj_step (2ms) + 独立 states.bin / events.csv"]
      RL1 --> MJ1
    end

    subgraph TODAY_B["今天已跑通链 B：安装版 ROS 管理器驱动隔离副本 (R28/R29/R31/R32 P×S)"]
      S2["installed31.py / r32_installed_study.py → ros29.py"] -->|"/go2_x5/ee/trajectory_json"| EEM["安装版 EETrajectoryManager (10Hz, 10mm 球面门禁)"]
      EEM -->|"/mobile_manipulator_mpc_target (14D)"| OCS["安装版 go2_x5_ocs2_node (冻结 DDP + WbcBridgeCore)"]
      OCS -->|"/go2_x5/arm/cmd"| MJ2["隔离 MuJoCo 消费者 (无原生执行器写权)"]
    end

    subgraph CORE_ONLY["通用核心链（目前仅用于 Mock E001 & 简化 E002/E005）"]
      A0["ScriptedAgent"] --> RT["src/rua/harness/runtime.py (Runtime.execute)"]
      RT --> BK["MockBackend / MobileBackend (简化小车臂)"]
    end

    subgraph UNVERIFIED["尚未实证打通（本轮保留边界，不混入结论）"]
      BR["XR Brain / LLM / MCP"] -. "未接入" .-> X1
      NAT["完整原生无硬件整机主动 I14 / 真机"] -. "R30 共享停止封存, 主动写入=0" .-> OCS
    end
```

### 关键模块映射表

| 模块 / 路径 | 关键符号 | 谁调用谁 | 单位与时钟域 | 写权与失败语义 |
|---|---|---|---|---|
| `src/rua/harness/runtime.py` | `Runtime.execute` | E001/E002/E005 脚本 | SI (m, s), 仿真秒 | 仅写 Mock/简化后端；安全停机立即终止 |
| `src/rua/harness/revocation.py` | `Authority`, `Permit`, `Ledger` | `scripts/r18_contract.py`, 单元测试 | 逻辑单调序 | 幂等/冲突/撤销墓碑；**未**直接运行于 R31 闭环 |
| `research/r31/controller.py` | `Script.observe`, `choose`, `compensation` | `agent.py` (100 Hz) | 位置 m / 误差 mm / 单调 ns | 仅向本地 Unix socket 发 11-double 包 |
| `research/r27/xr27.py` | `serve`, `Endpoint`, `Route` | `script27.py` (XR 托管模式) | gRPC/Struct + 单调 ns | 持有 XR Gateway 租约，转发至同一本地入口 |
| `wbc_mujoco_minimal/.../ee_trajectory_node.py` | `EETrajectoryManager` | `ros29.py` (ROS2 隔离图) | SI (m, rad), 控制器时间 | 唯一 `/mobile_manipulator_mpc_target` 发布者 |
| `outputs/SYS0-R29/.../ros29.py` | `offer`, `deliver`, `yaw`, `steer` | `series29.py` / `installed31.py` | 5 ms 采样, 2 ms 物理 | 强校验 B、时效 `<30ms`、10 mm 球面约束 |
| `research/r32/testbed/{plant32,solver32}.cpp` | `Dog`, `Bench32`, `main` | `common32.py` | SI (m, rad, N), 2 ms 物理 | 链接冻结库，保留全部安全保护 + 100 ms 求解护栏 |
| `research/r31/check_export.py` & `research/r32/verify_r32_independent.py` | `scan` / `verify_directory` | 独立进程只读复算 | 2 ms `states.bin` 真值 | 只读，零特权，不信任 Harness 自报成功 |

---

## 4. 历史实验证据分层总结（R1–R31，按后端严格分列）

| 阶段 | 后端层级 | XR/模型 | 核心可复用发现 | 严格不可外推的边界 / 历史反例 |
|---|---|---|---|---|
| **E001 / E002 / E005** | Mock & 简化小车臂 MuJoCo | 直连，无 XR/LLM | E001 45 对 5→20 成功、误报 20→0；E005 1,296 回合自适应 169/216 vs 规则 156/216，终检消除全部 12 次假成功 | 理想观测、简化小车臂；自适应在强推移下退步（1/12 vs 12/12）；不能外推至浮动四足 Go2-X5 |
| **E003 / R1–R17B** | 原生无硬件整机 + 隔离图 | 直连 | 空载双指宏在原生完成配对阻断/放行（R14.2）；发现禁用期旧 JSON 重绑进入 MPC（R17B）；确立 100 ms 双路反馈龄保护 | 原生世界绝对跟踪 RMS 29–44 mm 未过 10 mm；HOLD 后 TCP 仍漂移 51–56 mm；原生主动参考写入权限受限 |
| **R18 v2** | 隔离无执行器 MPC + 合成邮箱 | **真实 XR 托管** (`6865484ca`) | 复现 `XA/XB/XC/XD`；证明适配器清理无法阻止已越界旧包在原接收器重绑；来源校验延伸至所有者后旧包 0 放行且同几何新授权通过 | 无 MRT/控制桥/物理运动；`J2` 影子判决在缺撤销证前缀有漏放；RTC 切换存在间歇竞态 |
| **R19–R26** | 隔离同步/异步 Go2-X5 副本 + 原生观察 | 直连 | 保持活跃会话使连续交接 8/8 vs 静默 0/4（R26）；验证 HOLD 后 26–50 mm 沉降不可当作世界静稳；E002 消费端复核+中断 220/220 | 原生时钟回拨/超龄多次触发保护；副本不能替代原生准入 |
| **R27–R29** | 隔离 Go2-X5 副本 + 安装版 ROS 管理器 + XR 托管 | 直连 + **R27 XR 托管** | R27 10 段往返 4/4、脚本与 XR 托管均在决策等待 >10 s 后恢复；R28/R29 单次 I14 将首锚 RMS 43.6→29.7 mm，偏航辅助回位末秒位置 4/4 达标（姿态差 ~30°） | 位置达标≠位姿/抓取资格；放权 HOLD 后 24–30 ms 即离开 10 mm 域；原生启动与写入 0 |
| **R30** | 隔离副本 2,279 分支 + 原生 N 1 次 | 直连 | 403 对禁碰几何在受限构型域严格正下界（最紧指垫 0.3479 mm）；离线延长首拍输出在 88–148 ms 产生真实自碰反例；原生 N 在 B 前因臂反馈 103.87 ms 正确触发保护 | 受限域正下界不能证明异步动态留域；原生 I14 不准入 |
| **R31** | 隔离 Go2-X5 副本（151 回合）+ 安装版 ROS 管理器（10 回合） | 直连 | 复核 `V` 将误放从 5 降至 0；恢复将完成率从 4/12 提至 `K` 11/12、`R` 10/12（`p01_R` 求解超时）；撤销/重授权 2/2 与超期拒绝 1/1 通过 | **主比较 `R−K = −8.3 pp`**；追加组 **`R == T`（6/6）** 暴露确定性等待漂移退化；**安装版管理器 `0/10`** |

---

## 5. R31 独立复算与安装版 `0/10` 逐例失败树

- **标准库独立归档核验**（运行 `python3 SYS0-R31/check_export.py SYS0-R31`）：
  `validated 2159 archive members` / `verified 144 completed records, 7 interruptions, 2259000 steps, 298 real bindings, 74 clean local chains`。
- **7 次求解超时分布（均在首意图前由 5 并发 CPU 争用触发 100 ms `overdue solve`）**：`primary/p01_R`（1）、`via/v03_R, v03_F`（2）、`challenge/c01_F, c01_V, c02_R, c02_V`（4）。全部保留在分母中计零。
- **安装版 ROS 管理器 `0/10` 逐例失败树（依据 `outputs/SYS0-R31/c01/transfer/*/events.json` 与 `ros.json`）**：

| 序号 | 用例 | 首段误差 mm | 第二段误差 mm | 实发段数 | `|old_0 - xyz_0|` | `|ideal_2 - xyz_1|` | 首个确切失败事件 |
|---:|---|---:|---:|---:|---:|---:|---|
| 1 | `cal2` | 5.165 | 2.575 | 0 | **10.18 mm** | — | `n=1000` 入口 `['B','geometry']` 拒收（初始静态偏移已超 10 mm） |
| 2 | `fit1` | 5.487 | 2.325 | 0 | **10.32 mm** | — | `n=1000` 入口 `['B','geometry']` 拒收（初始静态偏移已超 10 mm） |
| 3 | `ros1` | **0.881** | 3.208 | 1 | 9.73 mm | — | `n=1760` 前驱门控拒收（未标定补偿，首段 `0.881 > 0.50 mm`） |
| 4 | `ros2` | **0.999** | 3.466 | 1 | 9.21 mm | — | `n=1760` 前驱门控拒收（首段 `0.999 > 0.50 mm`） |
| 5 | `cal1` | **1.533** | 3.301 | 1 | 9.38 mm | — | `n=1760` 前驱门控拒收（补偿过调，首段 `1.533 > 0.50 mm`） |
| 6 | `arc0` | **0.701** | 3.026 | 1 | 9.51 mm | — | `n=1760` 前驱门控拒收（相位 0 偏置误差，首段 `0.701 > 0.50 mm`） |
| 7 | `fit2` | 0.222 (过) | 2.937 | 1 | 9.20 mm | **12.74 mm** | `n=1760` `admission=['geometry']` 拒收（`|ideal_2 - xyz_1| = 12.74 > 10 mm`） |
| 8 | `fit3` | 0.227 (过) | 2.940 | 1 | 9.60 mm | **13.11 mm** | `n=1760` `admission=['geometry']` 拒收（`|ideal_2 - xyz_1| = 13.11 > 10 mm`） |
| 9 | `arc2` | 0.175 (过) | **1.606** | 2 | 9.69 mm | 9.80 mm (投影后) | 第二段径向投影将 Z 步幅由 `-4.44` 砍至 `-2.16 mm`，跟踪失败 |
| 10 | `arc3` | 0.295 (过) | **1.463** | 2 | 9.48 mm | 9.80 mm (投影后) | 第二段径向投影将 Z 步幅由 `-4.48` 砍至 `-2.25 mm`，跟踪失败 |

---

## 6. R32 独立研究判断与推进路线

基于上述实证审计，R32 采用**三线协同、严格隔离、科学结果优先**的实证路线（全部保留冻结控制器、10 mm 安装版球面门禁与全部安全保护）：
1. **研究线 I（R32 P × S · 安装版 ROS 管理器）**：实证检验我们的代数守恒定理，在原版 `EETrajectoryManager` + `go2_x5_ocs2_node` 上配对比较 `P0`（逐段径向投影 `arc`）、`P1`（固定姿态雅可比加权联合 QP）、`P2`（合法微偏航联合空间预留）与 `P3`（零姿态变化两子步联合反向），并比较固定 `K`、时间表 `T` 与实时状态 `R`（含延迟揭示与改目标探针）。
2. **研究线 II（R32 X · 直连 vs 真实 XR-Harness 托管）**：复用 `/home/leon/.cache/rua-r18-v2/xr` 与 `xr27.py` 的真实 `Worker → IPC → Gateway → RAP Runtime → Custom Endpoint` 链路接入 Go2-X5 物理闭环，配对测试正常交接、无后继、`release_on_completion` 生命周期冲突、同 ID 幂等/冲突、执行中取消、撤权后旧包迟到与同几何新授权，量化协议语义等价性与真实 gRPC 开销。
3. **研究线 III（R32 突破确定性退化 · 冻结 Go2-X5 三维物理扰动交接与真实桌面接触抓放）**：在 `testbed32`（链接完全相同的冻结控制器，新增可审计的牛顿外力扰动与 1-to-1 机器人模型不变的 `scene_tabletop.xml` 桌面方块环境）上，开展 9 臂（`F / V / K / T / H_full` + 4 项单因子消融）大样本冷启动配对物理实验，从根本上回答状态条件 Execution Harness 在非确定性物理扰动与接触故障下的净物理增益与失效边界。
