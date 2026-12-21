# 当前状态

P0、P1、P2A 和 P2B 的本地检查已完成。使用 [开发入口](START_HERE.md) 复现。
[CI 实时状态](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml) 与本机窗口验收分开记录。

- [E002 移动触达](../reports/E002.md) 在无显示环境中运行 10 个种子，均完成任务并达到 15 mm 阈值。最大末端误差 0.022 mm，限于已知位姿、简化底盘和理想位置控制。重复复位与坐标变换已测试。
- [RUA Studio](STUDIO.md) 的 Windows 原生渲染、Live 接收后台实验、Replay 播放、Playground 独立触达和抓取均已在本机窗口验证。工作台的机器专用快捷方式与原系统启动器保留在本地。
- [E001](../reports/E001.md) 仍为 45 对、90 个回合回放一致。完整组成功 20 次，基线成功 5 次。仅代表离散软件逻辑。
- [P2A](../reports/P2A.md) 的独立下落及接触检查已复跑。Ruff 与 60 项本地测试通过。
- [旧系统审计](research/LEGACY_SYSTEM_AUDIT.md) 区分了通用快照、SHIFT7 实际执行版本和本机 ROS 工作区。Go2-X5 与 WBC 仍独立运行，尚无 P4 适配器。
- 未配置硬件接口、训练、LLM 或 VLA 推理。尚未选定代码许可证。

下一步为 P3。已有抓取、抬升、放置和故障演示，可用于调试。先定义动态抓取评分、释放后稳定性和成对试验协议，再作成功率比较。保留持续抓空后重规划的底盘拒绝案例。
