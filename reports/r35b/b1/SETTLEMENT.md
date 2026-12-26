# B1.1　公共验收归属和历史只读复核

基线 3e1ef948f1b02eaeb658642f348551ee163fccc4，依据 main e2156d9f18ea5fc6740f3489d0185a31cc163cec。复现先于修复提交在 3c120621f016655cf806b036b6e688f98bd8ed9a。首次复现采用主审 RECOUNT.md 第二段的四个锁定模块，见 [原样输出](g2_counterexample.txt)。另一组反例从原机 sync_F1_direct 的 result.json 核验封存后取出合法物理评分，给只有一帧观测、不同目标的 sync_F2_direct 假会话。旧接口在 13 个输入变体均错误通过，严格预期失败测试全部触发。此实验没有执行物理动作，也未发现原 15 格实际串单。

## 结算协议 B1.1-v1/R34

公共 task.reconcile() 仅查看结果。旧式 score、receipts_ok、exit_code 参数被拒，未登记任务收到 EOF 始终保持 unknown。历史 run.py 属于固定 G2 对照，仅能在原提交复现，禁止在新版本沿用旧的字典式结算。新的可信仿真监督器使用 research/r35b/settle.py 的 SupervisedRun(task, process)，在独立 testbed34 子进程启动后、task.run() 前绑定一次。收尾时等待真实子进程退出、XR 关闭及接收线程退出，在关闭该会话 SQLite 日志之前调用 supervisor.finish()。重复调用返回首次终态。Agent 没有签发接口。

启动登记固定任务、规范目标及请求摘要、运行目录和进程身份、全新会话、传输会话和初始 owner、策略及依赖指纹、原点、时延和裁判版本。核对实际进程的可执行文件与工作目录。结算由监督器重新读取同目录原始记录，不接受外部打分。逐项核对实时反馈与 2 ms 状态、提议顺序和指令摘要、授权代次、发送记录、XR 终态、plant 接收和首个驱动证据。检查 42 秒和首次声明之前两个独立窗口、在先双垫悬空抬升及截止后的动作。输出 binding.json 与 settlement.json，记录来源摘要与回执摘要。异常保护优先，非零退出、证据缺失、明确拒绝、主动拒绝、取消和已验证交付分列。busy 保留原始拒绝号与 unknown。

信任边界为同进程受信任 Python 监督器和其私有输出目录，不防御可篡改进程内存或文件系统的敌对插件。公有方法无法凭字典、布尔标志或别的任务结果授权。线上来源绑定尚无新冷启动证据。原机只读重算使用 G2 原有任务键和已封存回执，不会补签当年没有记录的随机 session。握手和成功正例使用 CPU 夹具，未冒充新物理证明。

## 检验

- [历史复核](history/README.md) 和 [逐格五列](history/scores.csv)。10/10 声明前窗、10/10 截止窗均成立。研究参照完整 2/2，公共 Direct 3/4、XR 3/4，公共合计 6/8。两条 +40 ms 均保留 unknown。三条落地拒绝和两条撤权不计入交付。
- [重新核对 12 条公共记录](replay.txt)。匹配所有旧结论，4 个 busy 单列。B1 校验器强制 15 格及全部 9 对，篡改测试在读取锁定文件后再变更内存副本。固定旧版校验器和所有原表未修改。
- 原机首次修订的四个测试模块 86 通过。启动权限仅覆盖 CPU 和原始封存只读。无新增 XR、原生、MuJoCo 实验或控制器更改。

从仓库根执行以下命令。RUA_B1_ARCHIVE 仅在原机指向完整 v2 封存目录，缺少该变量时边界测试用经公开复算的 F1 评分列。

~~~sh
python3 -I -B research/r35b/b1_verify.py
uv run --locked pytest -q tests/r35b/test_{mobile,b1_history,b1_boundary,bound_judge}.py
.venv/bin/python -m research.r35b.settle_replay "$RUA_B1_ARCHIVE"
~~~
