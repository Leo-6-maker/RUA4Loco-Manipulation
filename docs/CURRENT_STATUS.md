# 当前状态

P0、P1、P2A 已完成本地验收。程序基线为 [6eddd77](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/6eddd77c4410e9adf03542b6bccb67632fc2292a)。
[CI 实时状态](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml) 与本地证据分开记录。

- 38 项测试通过，Ruff 检查与格式检查通过。复现步骤见 [开发入口](START_HERE.md)。
- [E001](../reports/E001.md) 共 45 对，全部 90 个回合回放一致。完整组成功 20 次，基线成功 5 次。仅代表离散软件逻辑。
- [P2A](../reports/P2A.md) 验证单箱体落地、静止接触及独立渲染。尚无移动操作物理任务。
- [旧系统审计](research/LEGACY_SYSTEM_AUDIT.md) 已区分通用快照、SHIFT7 实际执行版本与本机 ROS 工作区。尚无 WBC 适配器或原生复现。
- 未配置硬件接口、训练、LLM、VLA 推理或外部模型。未确定代码授权范围，暂不添加许可证。

下一步是 P2B / E002。先验证简单底盘、机械臂与目标之间的坐标变换、复位、可达性和误差，再决定何时加入动态抓取。
保留 E001 作为软件回归测试，不用 E001 结果替代物理实验。
