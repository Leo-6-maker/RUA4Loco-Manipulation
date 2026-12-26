# B1.3 真实 XR SDK 内存回环

**5 个独立会话符合预期。** 每个会话都通过上游 gRPC、Gateway、RAP 和自定义 submit_skill。端点只有内存接收器。无 plant、无仿真、无硬件、无物理写入。共享锁覆盖命名空间和子进程。隔离环境仅有回环网卡，设备列表限空设备、零设备、共享内存和随机源，缓存与工作树只读。

| 会话 | 真实回执与结果 |
|---|---|
| 旧适配器 | ID 1 本地未发，SDK failed，ID 2 同 owner 仍 failed 且无回调。旧源码仅在隔离 tmpfs 内重建，执行前与旧归档摘要逐字节核对 |
| 当前适配器 | ID 1 的 RPC 成功承载 withdrawn，sent=false，调用者仍收到 Withdrawn。ID 2 同 owner 可发。撤权后 ID 3 返回 PERMISSION_DENIED，无回调。新 owner 仅发 ID 4 的 CANCEL。内存只见 2、4 |
| 分发器明确返回 False | SDK failed，sent=false，没有 commands_sent |
| 丢 ACK | 内存收到 ID 11 一次。中继读到上游真实 succeeded / commands_sent，丢弃整个终态包并断链。调用方只见 EOF，账本 unknown |
| 丢请求 | 中继截断并丢弃整个请求，SDK 端未收，内存空，调用方仍只见 EOF，账本 unknown |

两种断链均发生在 Runtime 和 SDK 工作进程之间的本机 SOCK_SEQPACKET。中继按原字节转发，逐包留摘要。它观察到的终态只供事后审计，不回填调用方。没有在外部网络注入故障。两个案例分别在新 Python 解释器中重开 SQLite，启用 query_only 对账两次。无回执时两条均 unknown。提供内存事件后，仅丢 ACK 案例可确认内存收取，仍无物理证据。两条账本均保持原 unknown，承诺的文件摘要未变。断开传输的纯 CPU 准入测试中，同 ID 被 unknown 拒绝，后继运动被 session fenced 拒绝。未向 SDK 盲重发，也未证明失联时真机可停或撤权。

基线 `dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77`。上游稀疏快照与固定版本模块及描述符和前次一致。保存结果 [sdk.json](sdk.json)，SHA256 `c846e7f3abf155ca243def8392d271e3589cbf199afbb28ec8965cd23cd9e350`。离线检查及 pytest 不启动 SDK。最后一条仅限获准的原机隔离复验，独占锁忙时拒绝运行，输出至标准输出，不覆写既有结果。

```sh
python3 -I -B research/r35b/b13_sdk.py
.venv/bin/python -m pytest -q tests/r35b/test_b13_sdk.py
.venv/bin/python -I -B research/r35b/b13_sdk.py --probe
```
