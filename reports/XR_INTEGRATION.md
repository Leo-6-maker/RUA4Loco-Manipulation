# XR-Harness 上游源码审计与 Go2-X5 接入分析 (`XR_INTEGRATION.md`)

> 审计基准：2026-12-25 · 上游固定版本 `6865484ca739228f814a6a1485e0d66db23846c5`（本机路径 `/home/leon/.cache/rua-r18-v2/xr`）
> 配套运行环境：`/home/leon/.cache/rua-r18-v2/xrenv`（CPython 3.12.3, `grpcio`, `pytest`）

---

## 1. 上游能力与本方核心贡献的精确分层

| 组件 / 入口 | 本机验证路径 | 当前状态 | 上游提供的能力 | 本方 RUA 的核心独立贡献 |
|---|---|---|---|---|
| **XR Brain / MCP / Coordinator** | 未部署（文档见 `XR-RUA-System0-Review/README.md`） | `证据未取得`（本轮用脚本替代） | 高层模型会话、工作流工具发现、视觉快慢路摘要 | 不依赖付费 LLM/VLM，定义严格的物理效果与后继准入合同 |
| **Worker IPC Server** | `xr-cerebellum/.../execution/ipc.py:26-90` | `源码存在 + 测试复现 + 实际任务经过`（R18/R27） | `ExecuteAction` / `Control` / `Env` 分池；每次调用按 token/owner/device `revalidate()`；撤权返回 `PERMISSION_DENIED` | 绑定不可伪造的业务请求摘要、会话代次与物理世界坐标语义 |
| **Command Gateway** | `xr-cerebellum/.../execution/gateway.py` | `源码存在 + 测试复现 + 实际任务经过`（R18/R27） | `reserve` / `handoff` / `execute` / `cancel` / `_stop` / `revoke_owner`；租约代次防旧清理释放新租约；`stop_unconfirmed` 阻塞 | 区分“Gateway 租约空闲”与“底层 OCS2/WBC 参考已退场且物理静稳”；维持跨段主动控制权 |
| **RAP Connection** | `xr-cerebellum/.../cerebellum_robot/rap_connection.py` | `源码存在 + 测试复现 + 实际任务经过` | `Describe` 声明与 `pin`（`runtime_id` + `declaration_digest`）核对，防止设备能力漂移 | 仅声明本方真实可兑现的封闭 `robot/submit_skill` 能力，不套用双臂 `move_eef` 假设 |
| **RAP v3 Runtime** | `rap-runtime/src/rap/runtime.py:334-492` | `源码存在 + 测试复现 + 实际任务经过` | `motion.execute`、协作取消 `context.cancelled`、`release_on_completion`、`_stop_backend`、`finish_action` | 正确处理生命周期冲突（见第 2 节），并在 `finish_action`/账本中保留物理证据与未决状态 |
| **自定义 Go2-X5 Adapter (`submit_skill`)** | `research/r27/xr27.py` + `research/r32/xr_study32.py` | `源码存在 + 实际物理任务经过` | 上游无内置 `submit_skill`，提供 `MockAdapter` 扩展基类与 `object_schema` | 本方扩展：`scope="isolated"` + `sha256(payload)` + `session==owner` + 幂等/冲突账本 + 接入冻结 Go2-X5 物理闭环 |
| **Gateway 单元测试** | `xr-cerebellum/.../tests/test_command_gateway.py` | `本机实跑：78 passed, 8 failed` | 覆盖委托、租约、撤权、流丢失、延迟停止、终态释放 | 8 项失败均因子集缺 `cerebellum/client`（仅影响 teleop/resident-client 测试）；全部核心网关撤权/停机测试通过 |

---

## 2. 关键架构冲突与源码级实证

### 2.1 `release_on_completion` 生命周期冲突（源码第 380–388 行）
在 `/home/leon/.cache/rua-r18-v2/xr/rap-runtime/src/rap/runtime.py:380-388` 核实到：
```python
if outcome != "succeeded" or any(
        dictionary(self.capabilities[capability_key(t)].semantics).get("release_on_completion")
        for t in execution.status.targets):
    context.cancelled.set()
    try:
        await self._stop_backend("action ended")
```
- **物理后果**：若 `submit_skill` 声明 `release_on_completion=True`，每次单段技能正常完成都会触发 `_stop_backend("action ended") → Endpoint.stop()`。若适配器将 `stop()` 映射为物理 `HOLD`（退回关节锁存），则会立刻破坏 R26 已证实的连续会话前提（`HOLD` 后 TCP 24–30 ms 漂离、总沉降 ~50 mm，导致第二段无法承接）。
- **本方合法解法（绝不谎报空闲或关闭停止路径）**：
  1. 对连续控制会话内的原子技能调用，在 RAP 声明中显式设置 `release_on_completion=False`（已由 `research/r27/xr27.py:67` 实现），使正常完成时**不触发物理 HOLD**、保留活跃 OCS2 会话；
  2. **任何异常终态（`outcome != "succeeded"`）、客户端/网关主动取消（`cancel`）或 Worker 撤权（`revoke_worker`）仍严格走 `_stop_backend → Endpoint.stop()`**，并在 RUA 侧立即触发活动取消或安全释放；
  3. 明确区分两种托管粒度并分别实测：(a) 跨多次 XR `ExecuteAction` 请求的会话内连续交接（依赖 `release_on_completion=False`），以及 (b) `release_on_completion=True` 对照（实证其如何强制触发后端停止并阻断无重授权后继）。

### 2.2 历史固定版本 (`6865484ca`) 与上游 `main` (`4156958d0`) 差异
- **本机固定版本核验**：`xr27.py` 强制断言 `gateway_pb2` 与 `rap_pb2` 序列化描述符 SHA256 精确匹配 `459b8826...` 与 `cc394844...`（确认为 `6865484ca739228f814a6a1485e0d66db23846c5`）。
- **与上游 `main` (`4156958d0`) 的差异**：上游新版在 `Gateway` 中新增了设备级软件急停锁存（software e-stop latch）与只读状态查询，并调整了部分 ownership 测试；`ipc.py`、`rap_connection.py` 与 `rap/runtime.py` 核心路径保持一致。
- **研究边界**：设备级软件急停锁存可阻止新任务准入，但**不能替代** RUA 对在途 OCS2 窗口退役、底盘四足支撑与 2 ms 物理静稳的独立证明。R32 严格使用固定版本 `6865484ca`，不将上游新版混入历史基线。

### 2.3 Protobuf `Struct` 64 位整数精度陷阱
- R18/评审探针已证实：经 `ActionTarget.action`（Protobuf `Struct` → IEEE-754 `double`）传递相邻纳秒时间戳（如 `1800000000000000000` vs `...001`）会丢失低位精度导致碰撞。
- **R32 合同约束**：所有纳秒时间戳、请求 ID、代次（epoch）与 SHA256 摘要一律在 JSON 字符串载荷内编码并附整包 `sha` 校验，绝不依赖 `Struct` 浮点数字段传递精确整数标识。

---

## 3. R18 / R27 已有复用与 R32 直连 vs XR 托管汇合点

- **已有复用位置**：
  - `research/r27/xr27.py`：完整的本地隔离 XR 启动器（`Runtime` → `start_server("127.0.0.1:0")` → `Client.describe()` → `declaration_bindings` → `Gateway` → `Server.worker_environment` → `reserve_worker` → `MotionStub.ExecuteAction` → `revoke_worker`）。
  - `src/rua/harness/revocation.py` & `scripts/r18_contract.py`：单写者幂等账本（同 ID 同载荷仅查询、同 ID 异载荷报 `CONFLICT`、撤销后旧代拒收、同几何新授权放行）。
- **直连与托管的精确汇合符号（R32 Study X）**：
  - **直连路径**：`ScriptedHarness → DispatchEntry.submit(req_id, payload) → Go2-X5 testbed32`
  - **XR 托管路径**：`ScriptedHarness → XR Worker (MotionStub.ExecuteAction) → IPC Server → Gateway.execute → RAP Client → RAP Runtime → Go2X5Endpoint.execute(submit_skill) → DispatchEntry.submit(req_id, payload) → Go2-X5 testbed32`
  - **唯一汇合点**：`DispatchEntry.submit()`（完全相同的技能实现、业务幂等账本、代次围栏、安全保护与 Go2-X5 冻结物理闭环）。
- **身份映射链**：`xr_owner (CEREBELLUM_COMMAND_OWNER)` + `reservation_token` + `xr_request_id` → `payload.req_id` + `payload.sha256` → `rua_ledger_entry` → `plant_token` + `plant_epoch` + `plant_cmd_id` → `events.csv (step, sim_time)` → `ticks.bin (mpc_init_time)` → `states.bin (2 ms physics)`。

---

## 4. R32 XR 托管对照实验矩阵（Study X）

在完全相同的冻结 Go2-X5 物理后端上，对直连与 XR 托管分别执行两类测试：
1. **语义等价对照（对齐仿真决策相位）**：正常两段/三段连续交接、无后继静默、`release_on_completion=True` 生命周期冲突对比、同 ID 重试幂等、同 ID 异载荷冲突拒绝、执行中主动取消、撤权后旧凭据迟到拒绝、撤权后新 Worker 同几何新授权、正常释放与 HOLD 后重观测。
2. **真实托管开销对照（保留真实 gRPC/IPC 通信时延）**：记录每次 `ExecuteAction` 提交→收件→适配器进入→物理应用的全链路墙钟延迟分位数（P50 / P95 / Max）以及 `cancel` / `revoke_worker` 延迟，样本较小时全量列原值。
