# 运行架构

```mermaid
flowchart LR
  T[Task] --> A[Scripted agent]
  A -->|SkillRequest| H[Sys0 harness]
  H --> S[Skill registry]
  S -->|Command| B[Backend]
  B -->|Observation| H
  H -->|SkillResult| A
  B -->|Final ground truth| E[Evaluator]
  A -->|Reported outcome| E
  H --> R[Event log]
  E --> R
```

## 接口和时序

[公共数据类型](../src/rua/core/types.py) 使用右手世界系，初始前方为 +X，左侧为 +Y，上方为 +Z。
位置以米计，四元数按 `xyzw` 排列并检查单位长度。时间戳为本回合的模拟秒。
[后端](../src/rua/backends/base.py) 接受一个在途命令，声明技能集、步长与工作空间。
`start` 后逐步 `step`，可在步间取消。模拟时间预算与系统墙钟耗时分开。当前是同步的单线程夹具，
未来控制进程需独立运行，不能等待语言模型响应。

[技能注册表](../src/rua/skills/registry.py) 验证参数、构造世界系目标。执行层先检查能力、原生停机和预算，
再根据开关检查前置条件。每个未完成的步可检查目标移位和物体滑落。动作完成后重新读取观测。
超时、后端错误和安全停机直接上报。可恢复错误先执行有界修复，超额后上报脚本 Agent。
脚本重规划从观察开始，不复位环境，也不重新分配预算。结构化反馈开关决定上报记录的详细程度，
脚本策略仍按同一可重试判定行动。当前没有 LLM 推理。

| 证据 | 语义 |
| --- | --- |
| `accepted` | 后端接收了命令 |
| `execution_completed` | 后端完成了动作，可同时存在效果失败 |
| `effect_verified` | 观测支持效果为真或假，未验证时为 `null` |
| `task_success` | 独立评分器对最终状态执行任务谓词 |

请求可在接收前被拒绝。接收后可中断或失败，也可返回已完成或已验证。最终评分器单独读取
`ground_truth()`，不接受 Agent 的成功声明作为输入。E0 公开观测仍是理想状态，两个读数来自同一个夹具，
不能据此推断感知鲁棒性。`mujoco_smoke.py` 独立验证物理库，尚未实现技能后端。
