# Reliable Skill Handoffs for Robot-Use Agents in Whole-Body Loco-Manipulation

[本机 R18 v2 任务书](../plans/SYS0_R18_XR_HANDOFF.md) · [对照协议](../protocols/SYS0_R18_XR_COMPARISON.md) · [旧版实验边界](../protocols/SYS0_R18_VALIDATION.md)

## 研究问题与已知证据

在已有强执行管理与设备清理的条件下，**哪些证据足以让一个技能把机器人交给下一个技能？** 同一次停止，站立、再次触达、闭爪和持物行走需要的证据各不相同。研究价值取决于跨技能、跨本体的可重复增益。只修复一个节点，按工程结果报告。

- E001 / E002 保留为回归。简化 E005-R1 中，统一终检与恢复预算大幅缩小了策略差异。保持验证、恢复机会和恢复选择三者可分。
- [E003](../../reports/E003.md) 的绝对跟踪失败仍然有效。R14.2 证明在 WBC 站立时可否决或放行独立空载夹爪宏。R15 有一次刷新过期业务观测后完成动作的报告。它们没有提供合格配对成功率、持续持物或可复用的触达资格。
- [R17B](SYS0_R18_R17B_REVIEW.md) 报告禁用期旧轨迹在重新启用后进入冻结 MPC 的策略目标。9/9 目标匹配也可以匹配错误意图。32 点滚动一致支持沿用原绑定。不同时间、摘要、单项距离合格均不能确认意图有效。原生启动 0，未证实实际选用旧策略或发生物理运动。
- 新增本机报告称 Worker → IPC → Gateway → RAP → submit_skill 已在合成后端闭合，另有两项桌面适配器测试通过，51 项扩展测试中出现间歇性失败。R18 先查本机原档、版本与失败分母。计划不登记其为新复现，也不把上游 101 通过、1 跳过计入本方实验。

## 组件归属

XR 固定 [6865484](https://github.com/X-Square-Robot/xr-harness/tree/6865484ca739228f814a6a1485e0d66db23846c5)。[论文 v2](https://arxiv.org/abs/2612.26417v2) 用于动机，以下选择以实际路径为准。

| 决策 | 组件 | 接口和责任 |
|---|---|---|
| 本轮直接调用 | [Worker IPC](https://github.com/X-Square-Robot/xr-harness/blob/6865484ca739228f814a6a1485e0d66db23846c5/xr-cerebellum/cerebellum/platform/execution/ipc.py#L40-L77)、[Gateway](https://github.com/X-Square-Robot/xr-harness/blob/6865484ca739228f814a6a1485e0d66db23846c5/xr-cerebellum/cerebellum/platform/execution/gateway.py#L972-L1044) | 使用真实预留、控制者、重验、停止、反馈流与释放检查。全组保留上游保障。只读运行记录标识实际经过的层。 |
| 本轮直接调用 | [RAP 服务](https://github.com/X-Square-Robot/xr-harness/blob/6865484ca739228f814a6a1485e0d66db23846c5/rap-runtime/src/rap/server.py#L20-L40)、[原生动作收尾](https://github.com/X-Square-Robot/xr-harness/blob/6865484ca739228f814a6a1485e0d66db23846c5/rap-runtime/src/rap/runtime.py#L374-L413)、协议、Mock、上游测试 | 用隔离依赖和进程，复用 Describe / Read / Write、schema、动作状态、取消与查询。保留原请求去重。RUA 的意图账本覆盖不同作用域。 |
| 后续按需接入 | [Coordinator](https://github.com/X-Square-Robot/xr-harness/blob/6865484ca739228f814a6a1485e0d66db23846c5/xr-cerebellum/cerebellum/platform/runtime_authority.py#L420-L452)、Watcher、Monitor、Brain、任务持久化和回放 | XR 管任务与人工接管。脚本先固定动作序列。之后只替换任务规划者。Watcher 消费物理证据，不能签发原生许可。 |
| 借鉴机制 | [桌面端 stop / finish](https://github.com/X-Square-Robot/xr-harness/blob/6865484ca739228f814a6a1485e0d66db23846c5/rap-runtime/src/rap/adapters/desktop/driver/embedded_joints.py#L355-L384)、[厂商 IDLE](https://github.com/X-Square-Robot/xr-harness/blob/6865484ca739228f814a6a1485e0d66db23846c5/rap-runtime/src/rap/adapters/desktop/driver/embedded_joints.py#L113-L138) | 在 XB 重建与可用接口等价的排空、健康、设备状态和不明阻塞。SDK 任务空闲有设备语义。四足必须保持支撑，不能把厂商状态码或关节清零当作全身停止。 |
| 借鉴机制 | [Policy 派发前复核](https://github.com/X-Square-Robot/xr-harness/blob/6865484ca739228f814a6a1485e0d66db23846c5/rap-runtime/src/rap/policy.py#L278-L320)、[滚动窗口](https://github.com/X-Square-Robot/xr-harness/blob/6865484ca739228f814a6a1485e0d66db23846c5/rap-runtime/src/rap/waypoint_stream.py#L59-L107) | 沿用本方同绑定滚动。XR 双臂窗口不适配 EE + Base 的 14D。生成、已发、已求解、已采用分别维护进度。普通 [Read](https://github.com/X-Square-Robot/xr-harness/blob/6865484ca739228f814a6a1485e0d66db23846c5/rap-runtime/src/rap/io.py#L515-L546) 仍需检查真实成员的源时间、时钟与序号。 |
| 本方实现 | RAP Skill Adapter、Execution Harness、唯一参考所有者扩展 | 适配器只翻译、校验和返回证据。Harness 评估动态可行性与后继，管理首次授权、撤销和未决账本。实际所有者在每次绑定与最后发布处执行失效。安装端不可扩展时仅验证隔离候选。 |
| 本方独立维护 | 反馈保护、因果追踪、独立终检与评分 | 原保护独立运行。线上证据按当时可见范围使用。独立标签可读取事后真值，严禁泄露给策略。Studio 分列参考、策略目标、实选、命令应用、实测 TCP 和底座。 |
| 保持冻结 | 历史 Expert 的合规几何、原生 MPC/WBC/RL/PD、模型和原有保护 | 不新增并行写者。无 WBC 调权、独立 IK 接管、模型训练或以替代仿真冒充原生验证。 |

任务日志归 XR，物理意图账本归 RUA。可用同一关联键互查，禁止两个模块各自决定恢复并重复派发。脚本直连与托管入口走同一个本方核心和单一参考出口，只能分试次切换。

## 按证据推进的后续路线

此处 P0、P1、P2 表示撤销、动态可执行性、物理交接三个研究问题，保留仓库历史阶段编号和实验编号。

下列后续轮次是研究建议，不在本次任务授权内。每轮最多改变一个主要因素。物理闭环和保护链均合格后，才安排依赖它的下一动作。离线设计可提前。

| 轮次 | 要回答的问题 | 最小实验与退出条件 | 失败后的转向 |
|---|---|---|---|
| R18 v2 · P0 | 完整清理之后，旧意图仍能在哪里生效？ | 原 22 例、J0–J2、XA–XD 和隔离交集。展示至少一条旧请求与一条合法同几何新请求的因果链，标注证明到达的最远层。 | XB 已覆盖时保留负结果。无所有者扩展点时给最小接口差异，停止堆叠发送侧过滤。 |
| R19 · P1 | 冻结控制器在哪些状态下允许发起一个技能？ | 先只读复核历史和仿真回放。比较静态能力声明、时效检查、全身状态条件。同步核对世界 TCP、安装座变换、支撑/模式、参考首点及全窗、控制间隔与停止净空。分状态报告错放、漏放与未知。另行获准后只做同版站立、自然保持与静态交接。 | 若全窗一开始已违反 10 mm 入口或缺合法写口，给出不可行证据和可选合格技能。保持门槛，停止重复相同启动。 |
| R20 · P1→P2 | 一个受监督的无接触运动能否完成并可取消？ | 先取得所需资格和单独授权。沿原 C 的世界 +Z 10 mm、2.5 s 五次曲线、50 ms 采样、至少 1 s 稳定，绝对 RMS ≤10 mm、峰值 ≤20 mm、有符号进度 ≥4 mm，其他条件照旧。C 通过后单审反向、活动取消 E，再测新的合法触达。对照等时自然保持。 | 若授权与实际参考一致但运动失败，归为冻结能力边界。可退回合格空载技能对，不能宣称 reach 或动态操作。 |
| R21 · P2 | 相同的上一技能结果，能否正确放行不同后继？ | 按触达→闭爪、闭爪→抬升、抬升→持续持物→放回逐项验证。先核对工位重叠、净空、持续闭合接口与接触证据。原自动再开宏只算空载回归。 | 区分空抓、接触、物体跟随和滑脱。仅在验证通过后增加有限恢复，统一终检与预算。 |
| R22 · 移动操作 | 浮动基座是否带来独立的交接增益？ | 固定技能和脚本，比较静止、站姿变化、重定位后操作，再考虑持物移动。分解世界系和臂相对安装座的误差。预注册保留布局、独立启动、失败成本和配对统计。 | 若固定场景已能解释全部增益，收窄成异步控制系统交接研究。无合格移动能力不声称全身移动操作成功。 |
| R23 · 迁移与 Agent | 换规划者或控制后端后，贡献还保留多少？ | 先保持控制后端，脚本与 XR Brain 使用同技能和预算。再固定规划者换第二个后端，最后另审实验室真机。分别统计规划错误、执行错误与恢复成本。 | 无第二本体只报告单平台。无真机授权保持仿真。固定骨盆 G1 不替代动态站立。 |

**值得写成论文的最低证据建议**　一个强清理基线，至少一个真实下游异步边界的增量反例，一组能保留合法推进的正例，以及至少一个改变物理后继结果的受控实验。仅有合成邮箱差异时可提交接口与实验方法，物理收益仍待证。若结果显示完整适配器已解决问题，转向动态可执行性和按技能区分的后继证据，不主动削弱基线。
