# J1 候选使用边界

当前只允许 CPU、只读原件、合成反馈和隔离的 XR SDK 回环。新整机、真机及授权消费均为零。本目录不含批准文件。[主审决定](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/041a27f22999d2f000b165526c8cb35815063980/reports/audit_r36/G1_GATE.json)要求 agy 只读验收与 GPT-Chat 独立复审。联合树只有 Codex 写入，不合并任一开发分支。

## 当前可运行

在本机联合树根目录使用现有锁定依赖。无参数入口只输出关闭状态。真实 SDK 回环限主机具备已封存 XR 资源及 Linux 隔离条件时执行，使用独立的内存接收端。下列命令不需要也不会消费试点许可。输出写入新临时目录。

```bash
set -euo pipefail
source .venv/bin/activate
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
D=$(mktemp -d)
python -m research.r36_joint.launch
python -c 'from research.r36_joint.lock import verify; print(verify())'
python -m research.r36_joint.fx > "$D/fx.json"
python -m research.r36_joint.stress > "$D/stress.json"
flock -w 300 "$HOME/.cache/rua/r35-physics.lock" python -m research.r36_joint.recount > "$D/matrix.json"
python -B research/r36_joint/sdk.py > "$D/xr.json"
python -B research/r36_joint/sdk.py --portable-cpu > "$D/xr_nehalem.json"
python -m research.r36_joint.recount --sdk "$D/xr.json" "$D/xr_nehalem.json" > "$D/comparison.json"
python -I -B tests/r36b/g1/emit_cases.py > "$D/terminals.csv"
cmp "$D/terminals.csv" reports/r36b/g1/terminals.csv
python -m pytest -q -p no:cacheprovider tests/r36_joint tests/r36b/g1
```

完整分配见 [allocation.json](../r36b/inputs/allocation.json)。[环境](../r36b/g1/environment.json)、[来源](sources.json)、[真实选择器](selector.json)、[执行锁](lock.json) 一起固定。试点代码由本提交的完整 Git SHA 唯一指定，不使用将来的结果提交或分支浮动引用。复核所用 A 文件只来自 [固定提交](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/a614740bacc8ec641f329bbf538db3e7d5f4ccd5)，无未提交工作树文件。

## 仅供将来放行审查

**本轮禁止执行本节命令。** 主审须另行在 origin/main 发布 [authority.py](../../research/r36b/g1/authority.py) 要求的唯一 J1_APPROVAL.json，路径为 reports/audit_r36/J1_APPROVAL.json，阶段、执行 SHA、清单摘要和 160 格均须匹配，禁止补跑。原机先更新 origin 远端引用，使用已批准执行 SHA 的干净独立检出及相同锁定环境，保留原分支，输出父目录已存在且目标不存在。这是未来唯一整机入口。

```text
OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 .venv/bin/python -B -m research.r36_joint.launch --launch "$HOME/rua-experiments/r36-j1-first"
```

[执行器](../../research/r36_joint/launch.py) 在宿主进程持有共享锁，核主审 Git 决定、已推送祖先、锁定环境、资产、单进程及输入，独占落盘一次消费。完整分配预写，每格按原序建票，在独立命名空间复核隔离、资产、脚本、XR 所有者和消费凭证。盲评先行，结算与重启查询后核封。中断、保护、权限、证据或封存异常停审，保留可独立验证的物理判定与未完成分母。无单格、替补、续跑或重置入口。该路径只经拒绝与模拟测试，未验证实际物理工作进程、私有挂载或联调。
