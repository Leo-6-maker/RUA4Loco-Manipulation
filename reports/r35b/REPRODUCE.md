# R35-B 复现说明

## 公共接口

经授权的仿真监督器为每个任务分配一个独占 session，注入只接受公开任务和当前观测的 H1 决策提供者。普通脚本只使用 [example.py](../../research/r35b/example.py) 中的公共调用。以下函数可直接在已绑定的应用中运行。

```python
from rua.harness.mobile import MobileRequest
from rua.harness.runtime import Runtime


def scripted_agent(session, policy_provider):
    task = Runtime.mobile(
        MobileRequest(
            task_id="delivery-01",
            station="B",
            object_id="target_cube",
            goal_xy=(0.425, 0.900),
            deadline_s=42,
            max_retries=3,
        ),
        session,
        policy_provider,
    )
    task.run()
    return task
```

脚本不读物理真值，不处理凭据或 socket。也可在调用 run 前保留任务句柄，从另一线程 query()、cancel()。测试撤权时向 run 传入 cancel_when 回调，只接收 tick、阶段和是否携物。一个实例只调度一次，禁止未知状态重发。EOF 后 query 初始为 unknown，监督器待子进程退出、独立裁判和账本完成后才调用 reconcile，调用方再检查 query().verified。若收到保护帧，保护优先。原单技能接口使用 SkillResult.verified。只有经过验证的公共返回和独立检查均满足时才计入交付。

当前示例绑定特定双桌、站 B、单个物体和 42 s。接口接受的其他目标坐标未做本轮泛化实测。这里的用户脚本仍需已有的仿真监督器，不提供通用硬件服务或真实 LLM 接入。

## 审稿机

从仓库根运行以下命令，Python 3.11 即可。G1 快照去掉 --full。无需下载模型。

```sh
python3 -I -B research/r35b/recount.py --full
python3 -I -B scripts/check_r34_ledgers.py
sha256sum -c research/r35b/inputs.sha256
```

前者用公开摘要重算 42 秒末窗逻辑、任务和回执、去重、撤权顺序和分母，核对同步比较的内部一致性。它不会重新积分或从摘要恢复二进制轨迹。evidence.csv 列出每格原机文件的 SHA256，episodes.csv 的 evidence_sha256 锁定对应 hashes.json。events.jsonl 的 sim_step 是绝对物理步，tick 从原点计，指令 ID 与 epoch 取提议值，收到 CANCEL 或 release 时 plant 会把对应记录的 epoch 增 1。rpc_id 是外层 XR 请求，digest 是凭据位置清零后的 96 字节 SHA256。发送和接收壁钟为单调时钟纳秒，apply_step 是仿真步。apply 证据等级见工程报告。摘要不含凭据，完整轨迹保留在原机。

```sh
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest -q tests/r35b
```

全量回归在独占窗口运行。先核对未使用锁的历史进程，已有人实验时先做离线核查。下列回归需要新的独立输出环境，mock/headless 在带只读 configs 和 assets 引用、已安装本项目的空白外部目录中运行，脚本用绝对路径。

```sh
ROOT="$PWD"
mkdir -p "$HOME/.cache/rua"
LOCK="$HOME/.cache/rua/r35-physics.lock"
flock -n "$LOCK" uv run --locked pytest -q
cd "$(mktemp -d)"
ln -s "$ROOT/configs" "$ROOT/assets" .
export GIT_DIR="$(git -C "$ROOT" rev-parse --absolute-git-dir)" GIT_WORK_TREE="$ROOT"
flock -n "$LOCK" env -u DISPLAY -u WAYLAND_DISPLAY "$ROOT/.venv/bin/python" "$ROOT/scripts/check_mujoco.py"
"$ROOT/.venv/bin/python" "$ROOT/scripts/run_eval.py" --config configs/experiments/E001.yaml
"$ROOT/.venv/bin/python" "$ROOT/scripts/run_demo.py" --backend mock --task mobile_pick --seed 42 --fault first_grasp_failure
```

## 原机独占仿真

使用新的 shell，切至对应 execution_sha 的干净独立工作树。需要 Linux user/mount/net/pid namespace、flock、ip、匹配的本机 R33/R34 二进制、场景、控制器依赖、固定预编译缓存和上游 XR 稀疏源码及其独立解释器。构建清单和模型引用带有原机绑定，异机需要重新验证并单列版本。预置 RUA_R33_ROOT、RUA_R34_ROOT、RUA_SIM_ROOT 指向只读资产根目录，RUA_R35B_OUTPUT_ROOT 指向仓库外新建的空目录的规范绝对路径。上游缓存位置可由 RUA_XR_ROOT 和 RUA_XR_PYTHON 指定。本轮使用本机固定缓存。不要把任何本机凭据放入上述变量。

```sh
bash research/r35b/island.sh check
bash research/r35b/island.sh xr_probe
bash research/r35b/island.sh lift
bash research/r35b/island.sh sync_F1_reference
bash research/r35b/island.sh sync_F1_direct
bash research/r35b/island.sh sync_F1_xr
```

核对首组三路逐位比较后，按 matrix.json 顺序逐个调用同一脚本，末参数为剩余 run_id。脚本在外层取得同一把锁，未取得锁返回 75，不进入实验。每次独立隔离网络、IPC、设备和缓存，旧目录冲突停止。上游服务使用回环，控制链使用本地 SEQPACKET。不要套用旧启动器，不要自动重试未决动作。仅允许无真实硬件的独立仿真。

```sh
.venv/bin/python -m research.r35b.export "$RUA_R35B_OUTPUT_ROOT" "$RUA_R35B_OUTPUT_ROOT/review-new"
python3 -I -B research/r35b/recount.py --reports "$RUA_R35B_OUTPUT_ROOT/review-new" --full
python3 -I -B research/r35b/lift_report.py "$RUA_R35B_OUTPUT_ROOT/lift"
```

导出器要求目标目录不存在。它逐格校验原始文件哈希，再从 states.bin、ticks.bin、markers.csv 和 events.csv 重算裁判和三路对照。使用与运行时同一物理算法。另一个纯标准库入口独立复算公开摘要判据。完整轨迹只保留在本机，未声称第三方独立重积分。

## 附加核查

仅用公开文件可执行以下命令，核对 15 格、1,000 条末窗读数、命令时序、RPC 终态、拒绝、撤权和时延分位数。原始文件摘要用于索引，本命令不证明本机私有轨迹的完整性。

```sh
python3 -I -B research/r35b/verify_public.py
```

持有原机封存副本时，还可独立核对绝对步、末窗读数与每条手臂参考的观测时间。以下两个输出路径必须未使用。

```sh
python3 -I -B research/r35b/trace_audit.py "$RUA_R35B_OUTPUT_ROOT" reports/r35b "$RUA_R35B_OUTPUT_ROOT/physical-new"
python3 -I -B research/r35b/busy_audit.py "$RUA_R35B_OUTPUT_ROOT" "$RUA_R35B_OUTPUT_ROOT/arm-new.csv"
```

trace_audit.py 仅读取原有记录，不导入主评分器。busy_audit.py 对发送前最后一帧做事后检查，未改变任何控制指令。
