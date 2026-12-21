# RUA Studio

这是项目自建的 Windows 调试工具。MuJoCo 3.2.7 在 Windows 根据每一帧的关节位置和方块姿态渲染。WSL 中的 Python 进程负责执行技能、积分和记录。工作台通过本机管道读取数据，无需启动 WSLg、ROS 或网络服务。

## 观察和操作

- **原生观察 Live** 默认跟随 Go2-X5，空闲时显示静态原生模型。检查左上角来源和右上角运行编号。视角操作只影响本机画面。
- **实验回放 Replay** 默认按时间倒序展示原生记录。可按 E002、后台技能、独立测试或旧 E001 筛选。播放速度为 0.25 至 4 倍，可拖动时间轴、单帧切换或跳到首个异常。距离曲线显示末端至方块中心的距离，橙线标记当前位置。历史 E001 只展示离散的 X–Z 观测。XML 版本不匹配时需回到记录所用版本。
- **简化测试 Playground** 使用单独的模型和仿真状态。切换页面不会暂停任务。右侧可暂停、单步 20 ms、继续、停止或复位。控制只作用于 Playground。关闭工作台不终止外部启动的 headless 实验。

## 桌面入口

双击 **RUA MuJoCo**。空闲看到 MODEL 和 IDLE 后可旋转或缩放。后台 observe 运行时自动显示原生实验。batch 只更新状态，不发送连续画面。

- **DEMO · 播放 Go2-X5 记录一次** 自动进入 Replay，选择当前模型、摘要匹配且具有 WBC 应用和 HOLD 终帧的通过记录。优先 E2，其次 H0，同条件优先 R2 和首次确认。当前选择 9a020f01，约 20.25 秒。可暂停、拖动、重播或返回实时观察。Demo 不启动控制器、不运行简化技能、不循环。缺少合格记录会显示提示。
- **独立仿真** 用本机已配置的启动脚本在独立窗口启动。默认 Go2-X5，可选择 Go2-X5 + WBC。该入口独立于受管实验，本轮没有用它执行新实验。
- **简化测试** 仅当明确选择该页才创建测试会话。要查看外部 E002 发布，手动选择 Live 来源列表的「简化模型 · E002 后台」。原生模式不会自动接收小车画面。

## 简化测试步骤

1. 在简化测试选「抓取并放置」，选择「首次抓空」，点「应用并复位」，再点「运行任务」。观察双指接触、夹爪开度和恢复次数。向下滚动右栏查看逐项执行记录。
2. 在回放的「简化模型 · Playground」分类点「跳到首次异常」。找到 `grasp_failed`，用慢动作观察重试。
3. 切回简化测试，选「无故障」并复位。按「接近目标 → 伸手 → 抓取 → 抬升 → 放置 → 收臂」逐项执行。每步继承物理状态，每次调用单独录制。可以用「移动底盘」指定基座 X。单技能调用保留配置内的局部恢复逻辑。若希望只执行一次尝试，取消「局部恢复」后复位。
4. 取消「按种子生成位置」后可手动设定目标 X 和 Y。故障、位置和检查设置在「应用并复位」后生效。原生停止条件与执行预算一直启用。
5. 左键旋转，右键平移，滚轮缩放。用「重置视角」恢复相机。

## 在开发进程中发布状态

在 Linux 仓库根目录运行任意一条命令。所有命令都能在无图形环境中执行。

```bash
uv run --locked python scripts/run_e002.py --seed 42
uv run --locked python scripts/run_e002.py --task pick_place --fault object_slip
uv run --locked python scripts/run_e002.py --suite --speed 0
```

默认 1 倍速发布到 `outputs/live`，渲染端抽样读取。`--speed 0` 适合批量测试，只保存回放。
只有发布该格式的进程才会出现在 Live。多进程同时运行时显示最新启动且仍活跃的一条。
工作台启动的子进程在启动时导入代码。修改模型和技能后重开工作台，再运行独立测试。

每个回合在 `outputs/E002`、`outputs/skills` 或 `outputs/playground` 下独立保存。`frames.jsonl` 记录 20 ms 控制帧及起止状态。`events.jsonl` 包含请求、完成、验证、失败和恢复证据。`manifest.json` 记录版本与初始条件。完成写入 `metrics.json` 后本地目录才进入回放列表。回放按记录姿态显示，不会重新执行控制器。

## 从源码启动桌面端

先在 WSL 的仓库根目录完成 `uv sync --locked`。Windows 使用独立 Python 环境，已测试 3.10。将下面的发行版和 Linux 项目路径换成本机值。`desktop` 目录可通过资源管理器从 WSL 访问，也可以仅把该目录复制到 Windows。

```powershell
py -3.10 -m venv .viewer
.\.viewer\Scripts\python.exe -m pip install -r .\desktop\requirements.txt
.\.viewer\Scripts\python.exe .\desktop\open_studio.py --distro Ubuntu --project /path/to/rua-loco-mani
```

同一用户重复启动时会尝试切回已有窗口。公开仓库只包含通用入口。本机如配置了 Go2-X5 与 WBC，右上角按钮会调用各自独立的旧系统启动器。它们不共享 P2B 的控制器、时钟或实验记录。

## P2C 原生 Go2-X5

本机桌面快捷方式仍为 **RUA MuJoCo**。在 Live 空闲时查看 WSL 提供的初始状态。MODEL 没有控制器。执行 [E003 命令](START_HERE.md)时，原生 Live 会优先显示后台状态。标签分别标识启动、HOME、实际有命令应用与策略参考的 WBC、HOLD 和回放。运行结束后可在 Replay 的 **E003** 分类选择记录，点「跳至原生参考 / 保持」。青色为实测 TCP，橙色为求解器携带的目标。轨迹是最近显示过的样本，跳帧会重新累积。没有有效参考时误差留空。

在另一台 Windows 上启动通用入口时，将环境变量 `RUA_GO2_SCENE` 设置为 Windows 可读的 WSL 原生 `scene.xml` 完整路径。该路径位于本地仿真工作区的 `src/ctrl/rl_sar/src/rl_sar_zoo/go2_x5_description/mjcf`。先在 WSL 运行一次 `scripts/native_preview.py`。模型和网格仍保留在原工作区。原生观测副本使用原控制链，Windows 无权启动物理积分或发布控制命令。

右侧独立仿真下拉菜单保留原有两种启动模式，不自动向 E003 发布。Playground 继续操作简化仿真。当前原生夹爪与跟踪尚未通过资格，不提供原生抓取按钮。

## S0 原生实验台

- Live 启动时空闲显示 **IDLE**。MODEL 可查看静态姿态。DEMO 仅在明确选择后单次回放原生记录。PLAYGROUND 是简化模型。可固定 run 尾号，恢复「自动跟随」后按登记时间选择。Replay 和 Playground 不会随后台切页。
- 实验状态、控制器模式和连接状态分开显示。batch 只有状态心跳，observe 按最新帧显示。STALE / DISCONNECTED 可能保留最后一帧，不能据此宣告回合结束。关闭 Studio 不会向原生仿真发停止命令。结束后可点「进入本次回放」。原生受管期间禁用独立旧入口和手动执行。
- 在 Replay 选择 E003-R1 / R2 / S1，按尾号找记录。右侧下拉选 start、solver、HOLD request、HOLD ack 等事件，再点「定位事件」。start 对齐发送时刻或 H0 漂移开始。选择第二条记录后，青、橙两条曲线显示事件前 1 秒至后 4 秒的原始采样 TCP Z。缺同名事件不画对照。应用与策略来自匹配到的探针行。无匹配显示 unavailable。视频帧用于观察，毫秒时序读原始链路。
- 「保存观察」将当前 run、仿真时间、事件、文本和处理状态追加到独立文件。只读列举用 `uv run python -m rua.studio.feed`。标注不会触发机器人命令或影响评分。
- 原生诊断使用 `scripts/run_e003_r2.py`，沿用 R1 流程。默认 batch，可显式指定 `--mode observe` 做独立 H0 调试。原 R1 脚本保持冻结。正式组不手工并行启动旧脚本或其他任务。需要 WSL 外部工作区和相同指纹。早期不完整回合从 sim.bin 现场解码，缺样时不推断成功。

本轮推荐先在 E003-R2 选择 **df2b2b44**，对照 **a7832529**，定位 start 观察零增量后的下探。再查看 **6b2e5597** 和 **b0d86af5**，定位 selected 与 applied。E003-S1 的 **b7256cda** 只有 HOLD request 和 callback，没有 read 或 HOLD ack。可与 **79368d91** 对照，原始微秒顺序见 [R2 报告](../reports/E003_R2.md)。
