# B1.3 写前证据与独立回算

[在线会话](../../../src/rua/backends/system0.py)和[写前检查](../../../src/rua/backends/admission.py)在同一把锁内完成末帧选择、权限核对和唯一非空写入。模拟器等待、XR 往返和策略计算在锁外。记录 socket 接收时刻、锁内发布时刻和策略提取时刻。一个已到达但尚未发布的样本不能参加当次判断。上一条提议写前所用的最新帧可以成为下一次策略的输入。

- ARM、GRIP、RELEASE 每次重查四足、非行走、连续 55 步、水平速率小于 0.035 m/s、偏航速率绝对值小于 0.08 rad/s。CANCEL 保留独立停止权限，免除静稳与新鲜度等待，仍核权限、模式、代次、保护及数据有效性。重授权后只允许按顺序取消、交权。
- 采集年龄为当前仿真时刻减采集时刻，上限 25 ms。另设写前通道停更限制，异步取最新可见反馈的到达年龄 100 ms，同步取 8 s。前者是本轮工程选择，后者沿用同步 socket 等待上限。均不按提议寿命截断 40 ms 注入，也不代替原生保护。队列等待、写前锁等待、反馈推进和传输分别留时钟。
- R0、R1 共用上述约束。仅当 ARM 通过共同门，R1 再核忙标志和上次同代真实写出 ARM 的可见选用。对齐首次有效回显的 tick，不能用在写前已收到的帧、未来回执或事后 last_submit 推断。独立回算对每次提议给出两种规则在**同一实际写入历史**上的判断，不模拟另一策略的后续物理结果。
- `gate_evidence(session)` 输出检查、接收可见时间、策略提取时间、绑定、调度、终止和授权栅栏。其余输入沿用 feed.bin、policy.bin、decisions.csv 和 result.json 中 sent、withdrawn、revocation。`verify_gates(session)` 独立复算全部非空投票，定位首处矛盾。未知传输和已写丢 ACK 保持未知，本地写出计数与未知数可以重叠。单独门控通过不授予任务成功。
- 此前 15 格缺少锁内可见时间，不能补签。原机再次只读执行旧固定输入检查，270 条 ARM 中 R1 标记 4/4 busy，未误拦 266 条接纳。投影摘要为 `2fef52966e5bf33659f25b5b13fb2b7744a007b24e3f637448f942e8a0a84cd3`。B1.3 独立投票在合成输入上核对，不据此推断真实冲突减少。

```bash
.venv/bin/python -m pytest -q tests/r35b/test_b13_gates.py tests/r35b/test_arbitration.py tests/r35b/test_mobile.py
.venv/bin/python -B -m research.r35b.gate_replay "$RUA_B1_ARCHIVE"
```

CPU 测试 102 项通过，含 48 项新增样例。无物理启动。
