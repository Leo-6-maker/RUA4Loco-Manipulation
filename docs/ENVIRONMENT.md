# 环境审计

记录初次验收的环境，复现以 [锁文件](../uv.lock) 与 [自检脚本](../scripts/doctor.py) 为准。公开记录省略用户名、设备名和认证细节。

| 项目 | 本机核验 | 对 RUA 的影响 |
| --- | --- | --- |
| 主机 | Windows，约 31.7 GiB 可用物理内存总量 | 开发在 Linux 文件系统内完成 |
| Linux | WSL2 Ubuntu 24.04.5 LTS，内核 6.18.33.2，x86_64 | 推荐目录 `~/projects/rua-loco-mani` |
| CPU | i7-1165G7，4 核 8 线程 | E001 和接触测试使用 CPU |
| WSL 内存及磁盘 | 总内存约 19 GiB，Swap 8 GiB，根分区当时空余约 937 GiB | 未估算训练能力 |
| GPU | MX450 2048 MiB，驱动 581.95，驱动报告 CUDA 13.0 | 未发现 `nvcc`，未验证 CUDA 计算。驱动数据显示的版本不能证明工具链可用 |
| Python | 系统 3.12.3，Conda 有 base 和独立课程环境 | 未更改两者。项目使用 uv 0.14.0 与 CPython 3.11.18 |
| Git | WSL Git 2.43.0，Windows GitHub CLI 2.57.0 可从 WSL 调用，账号与仓库所有者匹配 | Linux 侧未另装 gh，仓库使用 HTTPS |
| 图形 | WSLg，DISPLAY 与 WAYLAND_DISPLAY 均存在 | 无显示物理测试和独立 RGB 探针均通过 |
| MuJoCo | 系统 Python 初查无包，旧控制栈自带 C++ 3.2.7 | 项目开发环境独立安装 Python MuJoCo 3.2.7、NumPy 2.2.6 |
| 旧控制环境 | 独立 Ubuntu ROS 2 Jazzy 工作区 | 本次只读审计，没有执行原生控制链或训练 |

`uv sync --locked` 默认安装开发组，包含测试、检查和物理自检依赖。
`uv sync --no-dev --locked` 只安装核心运行依赖，适合独立运行 E0。
开发环境约占 148 MiB，不包含 uv 缓存与 Python 本身。项目不需要 CUDA、ROS、模型权重或 API 密钥。
图形故障应与物理检查分别排查，参见 [P2A](../reports/P2A.md)。
