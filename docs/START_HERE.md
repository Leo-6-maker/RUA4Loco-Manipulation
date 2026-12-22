# 开发入口

本机 [SYS0-R7](../reports/SYS0_R7.md) 保存在独立工作树 `rua-sys0-r7`。从该目录运行 `uv run --locked python scripts/run_r7.py inspect` 查看剩余预算与停止条件，使用 `verify` 核查本地证据。仅复查已封存的 g01，禁止恢复在线队列。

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

## 原生 Go2-X5 仿真

先读 [Expert 审计](research/EXPERT_REUSE_AUDIT.md)、[E003 协议](protocols/E003_NATIVE.md) 和[失败记录](../reports/E003.md)。
当前仅使用已构建的本机独立仿真工作区，包含 ROS 2 Jazzy、CPU LibTorch、原生模拟器、控制器、既有腿策略、Xvfb 和本机环境脚本。桌面和历史实验的专有依赖不随库分发。不要把真实硬件接入测试域。

```bash
export RUA_SIM_ROOT="$(realpath ../wbc_mujoco_minimal)"
uv sync --locked
uv run --locked python scripts/native_preview.py "$RUA_SIM_ROOT"
uv run --locked python scripts/native/build_probe.py "$RUA_SIM_ROOT" "$HOME/.cache/rua-e003"
uv run --locked python scripts/run_e003.py "$RUA_SIM_ROOT" --trial hold
```

构建工具核对本机模拟器源文件摘要，将仅增加采样的编译单元通过标准输入送给原编译器。使用已有 CMake 构建选项，产物留在外部缓存。未修改原工作区源码或原可执行文件。其他版本需先复核观测点。原生测试使用本机共享内存、独立域 72、唯一仿真收件端和不含 RViz 的原生控制启动。每次只运行一项。进程中断和未通过的指标都要保留。

以下命令用于复查已知失败路径。核对首点连续性风险和 HOLD 漂移后再复跑。不会自动发起 E004。

```bash
uv run --locked python scripts/run_e003.py "$RUA_SIM_ROOT" --trial track
uv run --locked python scripts/run_e003.py "$RUA_SIM_ROOT" --trial base
uv run --locked python scripts/compare_e003.py outputs/E003/*d5719114 outputs/E003/*f1c29700
```

最后一条读取本机保留的两次历史运行。其他机器可用各自同配置的两个目录替换。对比程序核对模型、配置、构建、输入文件摘要和 B 阶段，未声明进程内复位。通过 `RUA_SIM_ROOT` 显式启用原生资产映射测试，未设置时公共 CI 仅跳过该项。
