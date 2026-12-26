# J1 条件入口与预先固定的判决

授权只取 [M 的任务书](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/34134040553ef248398bae335af6165c7078a038/docs/plans/R36_NIGHT.md) 和[许可原件](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/34134040553ef248398bae335af6165c7078a038/reports/audit_r36/J1_CONDITIONAL.json)。本页记录执行设计。是否已消费、是否实际运行须核对独占标记及后续报告。不要根据本页复跑。旧 ENTRY.md 的物理命令不适用于这批。

## 身份与环境

- M 固定为 `34134040553ef248398bae335af6165c7078a038`。许可 SHA-256 为 `82f105b75fa2f85cb3bcd6b39440ab2b61a2d22bbec3c33e2cfcef85d0a86e20`。门禁原字节来自 M。B 的 authority.py、allocation.py 与 v1 拒绝行为保留。没有生成旧版批准书。
- A 源及终版 FX 均为 `a614740bacc8ec641f329bbf538db3e7d5f4ccd5`，B 为 `d98116924d6a40409aaf771e6c9e65cf9da667de`。本次接续 `3645c7819cbb64d9563543cbed85f516515f9d12`。原 J1 报告的内锁原字节另存 [lock.72916f10.json](lock.72916f10.json)，历史 SHA256SUMS 仅调整该路径。新 [lock.json](lock.json) 与 [外层执行锁](execution_lock.json) 固定 E 的全部执行输入。E 不含自身 SHA，Q 必须是只增加九份验收 JSON 的直接子提交。
- 唯一公共 Runtime / XR / Socket 通路，异步实时 500 Hz 隔离仿真，100 Hz 反馈，42 s，原 G1，最多 3 次恢复。禁止修改模型、策略和参数。环境每格重验，脚本、缓存、控制器使用私有原件，动态库只作只读 ELF 依赖解析。对实际选择、进程使用与本机静态存在分别取证。时延是独立分层因素，不沿用历史结局。
- 计算资源按 24 格 B3 和 12 格 B4.3 原件峰值的四倍加缓存，与 96 MiB 取较大者，每格预留两份，另加 8 GiB。检查 WSL 及 Windows 存储余量、可用 CPU、内存、负载与独占锁。无外部模型和安装版 ROS 整机入口。

## 离线复核

所有命令在原机指定干净检出根运行，使用各自 `.venv` 和已核验原件。独立复核者用独立的 E 导出，按脚本核对归档每个文件，从原始前缀和终版输入计算并给出投影。E 内的工具见 [collect.py](../../research/r36_joint/collect.py)、[proof.py](../../research/r36_joint/proof.py)、[独立程序](../../tests/r36_joint/offline_independent.py)。完整 CLI 清单、日志摘要和原始投影随 Q 提交。公开的 [FX](fx.json)、[矩阵](matrix.json)、[压力流](stress.json)、[原件首差](prefixes.json)、[终态反例](../r36b/g1/terminals.csv) 仅在 E 重新生成且原字节相同时引用。XR 在 E 新开 35 个 SkylakeX 和 35 个 Nehalem 合成反馈会话，后者只作数值诊断。private test proof 使用独立临时目录和测试锁，启动真实隔离与 SDK，不调用 plant。所有历史取证为只读。

~~~bash
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
uv sync --locked
.venv/bin/python -B -m research.r36_joint.night
.venv/bin/python -B -c 'from research.r36_joint.host import verify; print(verify())'
# E 推送且 CI 成功后，原 E 验收取证，仅限新证据目录
.venv/bin/python -B -m research.r36_joint.collect --collect
# 独立导出，不写作者的项目树。PY 指向锁定的虚拟环境解释器
"$PY" -I -B tests/r36_joint/offline_independent.py --history-root "$R34" --git-source "$REPO" --archive-sha "$E" > "$REVIEW"
# 回到联合树 E 后重查来源、重建各组并输出唯一 Q 材料
.venv/bin/python -B -m research.r36_joint.collect --bind "$REVIEW"
~~~

仅在已推送 Q 为远端头时，另一洁净 detached E 可以用 `python -B -m research.r36_joint.night --verify` 只读验证。唯一实际消费命令由 execution_lock.json 的 command 字段记录。该命令没有格号、输出覆盖、重发、替换授权或恢复选项。禁止外套同名 flock。先查版本、精确 push CI 和网络时间、Q 全组、E 原件摘要、独立程序、资源与状态，在锁内再审后由 M 的 run 调用原 _consume，仅成功消费一次。签收、盲评、归档不得借用早期任务的标签或密钥。

## 采集与判定

- 把北京时限同时换算为墙钟、单调钟、含休眠的启动钟，取最早截止，与 GitHub HTTPS 响应时钟交叉核验。启动前预留至少 160 分钟采集、45 分钟报告，另留远端核验与首格启动余量。01:15 截止首格，04:25 前开末格，04:30 前所有本批仿真退出。04:50 停开发和推送，05:00 前交接。
- 独立父进程看守单线程协调器和本批隔离子树。每格 150 秒看守上限，绝对截止另提前 45 秒开始收拢。实际开始前再次核钟与 FD。看守异常先通知原 Runtime 走取消与交权，12 秒未排空中断协调器，25 秒仍阻塞仅终止本次新建的会话进程组。宿主用原子票据先写整表、逐格意图与摘要。隔离进程冻结物理裁决后才允许执行结算，宿主复查封存、重新读取物理原件并对照。技术问题、失锁、任一原生保护、物理违规、越权、公共虚假成功、未决、时钟及证据异常均停批，无替补。
- 普通未交付、超时、诚实拒绝和已处理 busy 保留。已脱抓但未触地与地板接触分列。既有独立裁判将地板接触列为 violation，B 的 floor 终态反例要求停审，沿用此规则。过早的内部声明与对外虚假成功不同，前者不能通过验收，后者立即停批。
- 一项需要预先分清的边界是冻结 plant 的主动交权。普通策略拒绝会使 OP_RELEASE 之后只保留 120 个物理步。仅当策略真实提交 ABORTED、无声明、收端与首次驱动都证明原 HOLD 锁存且轨迹恰止于该步加 120、控制及回放完整、无违规或未决、正常 EOF 和进程退出、提交与重启查询及调用方一致收到未知，才可按正常拒绝进入下一格。保留 G1 原 stop_review、物理 NA、验收 NA、分母及零成功贡献，单列该判别。缺一帧或缺任一证据均不能套用。见 [具体条件](../../research/r36_joint/closeout.py)。
- 唯一主终点为 42 秒独立安全物理交付。以每臂 32 格报告，缺证和未启动不当作实测失败。声明、实际接收、执行器验收、支撑、脱垫、恢复与代价分列。报告 11−S、11−00、11−01、11−10 和交互的同区组配对，缺对给界限，不外推至留出确认或真实部署。
