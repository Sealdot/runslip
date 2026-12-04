# 安装开工签 RunSlip

将发布版源码解压到本机，在含有 `runqueue.py` 的目录执行以下命令。核心 CLI 使用 Python 3.9 或更高版本及其标准库 `sqlite3`，安装、演示和队列回放均可离线进行。

## macOS 和 Linux

```sh
python3 --version
prefix="$HOME/.local"
python3 tools/install.py --prefix "$prefix"
"$prefix/bin/runslip" demo
```

`--prefix` 默认为 `~/.local`，也可指定其他可写目录。安装器把程序、示例、技能和许可证放入 `$prefix/share/runslip/`，并创建相对链接 `$prefix/bin/runslip`。命令使用 `PATH` 中的 `python3`。整套前缀可以一起移动，程序在新位置仍能找到示例与技能。

把入口加入当前终端后，可以在项目目录直接使用命令。

```sh
export PATH="$prefix/bin:$PATH"
runslip --help
```

## Windows

在源码目录打开 PowerShell。使用 Python Launcher 的机器可执行以下命令。若 Python 以 `python` 命令安装，将 `py -3` 换为 `python`。

```powershell
py -3 --version
py -3 runqueue.py demo
py -3 runqueue.py --help
```

## 用虚构数据验收

`demo` 在内存中回放两个项目。观察 `give-1` 一行，设备已归还，队首仍为 `atlas`。`review-2` 签收后，队首才变为 `birch`。要验证退出后还能读取队列，可将同一批事件写入临时账本。

```sh
trial=$(mktemp -d)
runslip --db "$trial/queue.sqlite3" apply "$prefix/share/runslip/examples/two-projects.json"
runslip --db "$trial/queue.sqlite3" status
```

首次导入返回 `added: 14` 和 `head: birch`。再次执行同一条 `apply` 返回 `added: 0`。日常命令默认使用当前工作目录内的 `.runqueue/state.sqlite3`。多个终端要操作同一队列时，在子命令前传入同一条 `--db` 路径。

另附的 `demo-plan.json` 供手动派单试点使用。准备试点时，将模板复制到独立工作目录，在模板旁建立 `atlas` 和 `birch` 两个工作区。计划中的相对路径以模板的位置为准。

## 更新与移除

安装器遇到已有的 `bin/runslip` 或 `share/runslip` 会退出并保留原内容，失效的同名链接也算占用。前缀及其中的 `bin`、`share` 使用普通目录。升级时将新版装入另一个前缀，先跑通 `demo`。正式切换 `PATH` 前，等现有派单和账本写入结束，再备份账本与同级运行材料。回退时将 `PATH` 指回旧版，用对应的账本副本核对 `status`。

移除前可用 `readlink "$prefix/bin/runslip"` 核对目标为 `../share/runslip/runqueue.py`。只移走该链接和对应的 `share/runslip` 目录，共用的 `bin`、`share` 以及项目账本原地保留。

## 发布材料与维护

| 材料 | 首版范围 |
|---|---|
| 安装内容 | 入口 `runqueue.py` 及同目录模块 `codex_dispatch.py`、`pilot_loop.py`、`review_packet.py`、`sim_resource.py`。离线能力盘点、路由、模拟接收端与示例也随命令安装。完整清单见[安装器](../tools/install.py)。 |
| 演示和技能 | 双项目事件供离线回放，另附手动试点用的计划模板、协调技能说明和 macOS 采样脚本。[虚构事件](../examples/two-projects.json) · [计划模板](../examples/demo-plan.json) · [技能](../skills/coordinate-project-runs/SKILL.md) |
| 源码版随附材料 | 安装器、测试、CI、使用反馈模板、使用说明、路线图和版本记录。评测目录含协调成本模拟和手动联网探针，另有手动触发的模拟器验证工作流。[CI](../.github/workflows/ci.yml) · [成本模拟](simulation.md) · [评测说明](evaluation.md) · [手动设备验证](../.github/workflows/simulator.yml) |
| 许可 | 项目采用 MIT，署名为 `2026 RunSlip contributors`，安装副本附带许可证原文。评测引用的数据集沿用各自的许可。[MIT 许可证](../LICENSE) |

维护安装清单时，将新增的运行模块、公开示例或技能资源按源码相对路径加入 `tools/install.py` 的 `PAYLOAD`。从干净源码目录执行 `python3 -m unittest discover -s tests -v`，Windows 可用 `py -3 -m unittest discover -s tests -v`。安装测试在临时目录内运行，覆盖前缀移动、路径冲突和并发安装。[安装测试](../tests/test_install.py)

CI 在 Linux、macOS、Windows 上以 Python 3.13 运行虚构演示和离线测试集，Linux 另测最低版本 Python 3.9。POSIX 进程组和文件锁用例在相应系统使用替身。GitHub 托管环境会获取源码和解释器，测试本身只使用本地材料。真实 Codex、Xcode 设备和联网数据探针由维护者在单独的手动验证中运行，发布记录分别注明系统、工具版本和观察结果。

制作源码归档前，用 `git ls-tree -r --name-only HEAD` 核对候选提交的文件清单。自定义 `--db` 时，派单记录和试点材料会写入同级的 `<账本名>.dispatch/` 与 `<账本名>.artifacts/`。真实账本、提示词、原始证据、审阅回执、设备标识和凭据留在本机，放在源码目录之外或项目的 `.runqueue/` 内。公开案例使用可独立回放的虚构材料。
