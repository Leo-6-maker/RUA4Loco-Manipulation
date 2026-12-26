# R35-B 回归记录

物理执行 SHA 分配见 [manifest.json](manifest.json)。G2 结果只增加独立读出、核对脚本及回归与证据。没有重新执行失败的物理格。下列本机软件检查通过，原始输出保存在工作树外。

| 检查 | 结果 |
|---|---|
| uv sync --locked | 22 个包解析，21 个安装包核对 |
| uv run --locked ruff check . | 通过 |
| uv run --locked ruff format --check . | 通过 |
| uv run --locked pytest -q tests/r35b | 83 通过，包括延迟反例、真实 C++ 校验片段、故障夹具、发布清单复核和篡改负例 |
| uv run --locked pytest -q | 810 通过，6 跳过 |
| python3 -I -B scripts/check_r34_ledgers.py | 原始 404 条账本检查一致，未把检查当作物理重跑 |
| E001 | 90 个 mock 回放通过。baseline 5/45，20 次假成功事件。harness 20/45，0 次假成功事件 |
| mock mobile_pick、seed 42、first_grasp_failure | 一次重试后完成，无假成功 |
| headless MuJoCo 3.2.7 | 独立方块 20000 步，dt 0.002 s，4 接触，终高 0.049892 m |
| 原始评分和密封 | 主矩阵 15 格原文件重新散列、二次读取，10 个完整末窗，5 个短 HOLD，无保护终止 |
| 独立复核 | 1000 个末窗采样、1132 条命令、2 次拒权，9 对同步轨迹数值一致。未重积分 |

整库跳过项目是 test_harness_v2 的 1 项空参数集、test_r10_expert 的 3 项本地冻结数值源和规划器依赖、test_r11_handoff 与 test_r11_life 各 1 项本地输入或轨迹。R35-B 没有跳过项目。G0 的测试模块重名、首次收集时测试路径问题、G1 文档排版失败均已修复。G2 负例首次运行正确发现篡改，但测试预期异常文本多写了 max_，修正匹配后全量通过。详细流程见 [复现说明](REPRODUCE.md)。

CPU、mock、上游回环测试和真实物理任务分开计数。两格 +40 ms 的端到端结果仍是 unknown。软件回归成功不改变该判决。
