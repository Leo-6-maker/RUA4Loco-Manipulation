# 开发入口

先读 [当前状态](CURRENT_STATUS.md) 和 [路线图](../ROADMAP.md)。默认在 WSL2 的 Linux 文件系统中开发。
已经克隆时直接进入项目目录。首次使用可按 [README](../README.md) 克隆。

```bash
export PATH="$HOME/.local/bin:$PATH"
cd ~/projects/rua-loco-mani
uv sync --locked
uv run python scripts/doctor.py
uv run ruff check .
uv run ruff format --check .
uv run pytest -q
```

## 先复现一次抓空

```bash
uv run python scripts/run_demo.py --backend mock --task mobile_pick --seed 42
uv run python scripts/run_demo.py --backend mock --task mobile_pick --seed 42 --fault first_grasp_failure
uv run python scripts/run_demo.py --backend mock --task mobile_pick --seed 42 --fault persistent_grasp_failure
uv run python scripts/run_eval.py --config configs/experiments/E001.yaml
uv run python scripts/replay.py "$(ls -td outputs/E001/*/ | head -1)"
```

单次演示会打印模拟时间、每次技能调用、错误码和保存位置。持续失败场景预期输出 `task_success=false`。
进程正常结束只表示记录完成。加入 `--method baseline` 可运行同一任务的基线。

## 再验证物理环境

```bash
env -u DISPLAY -u WAYLAND_DISPLAY uv run python scripts/check_mujoco.py
uv run python scripts/check_mujoco.py --render
```

第一条在无显示环境中验证下落与接触。第二条可选，单独检查一帧 RGB。两者都不会启动 Go2。
[RUA Studio](STUDIO.md) 统一桌面入口，Go2-X5 与 WBC 保留独立的工作区。不要把旧环境的 ROS、动态库或 Conda 路径写进本项目。

## 运行移动操作并查看轨迹

```bash
uv run --locked python scripts/run_e002.py --task pick_place --fault first_grasp_failure
uv run --locked python scripts/run_e002.py --suite --speed 0
```

第一条接入 Live，第二条只保留回放。参见 [E002 协议](protocols/E002_MOBILE_REACH.md) 和 [本地调试指南](STUDIO.md)。

## 修改与复查

- 改恢复策略，先检查 [执行层](../src/rua/harness/runtime.py) 和 [判定规则](../src/rua/harness/checks.py)。
- 改评测条件，复制 [E001 配置](../configs/experiments/E001.yaml)，使用新实验编号并写清唯一变量。
- 读 [实验协议](protocols/E001_MOCK_RUNTIME.md) 和 [结果](../reports/E001.md)。后端新增时先验证接口、时钟、复位和中断。
- 接入旧系统之前读 [审计记录](research/LEGACY_SYSTEM_AUDIT.md)。当前无需外部模型或机器人。
