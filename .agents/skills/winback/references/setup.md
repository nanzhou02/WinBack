# 接入与排障

## 首次使用

只在用户要求配置或排障时做相应操作。项目级 Skill 位于可信 WinBack 项目根下的 `.agents/skills/winback/SKILL.md`。使用本地 Codex 打开**项目根目录**，确认目录里有 `winback_mcp.py` 和 `windows`。在 Codex CLI 或 IDE 输入 `/skills` 或 `$winback`。若没有发现，检查是否多套了一层文件夹、漏解压 `.agents` 或有同名技能，再重开会话。其他 Agent 需要支持本地 Skills，或由用户将本目录作为指令资料，并提供所需的本地工具。

### Windows 单窗口

同一用户的本机 Windows 桌面、普通权限、.NET Framework 4.8 及其编译器和 WPF 即可。无需 Python。要打开授权面板，可由用户双击项目里的 `windows\Start.cmd`。仅当用户明确要求在本地编译并打开面板时，Agent 才可从已核实的项目根运行 `.\windows\Start.cmd`。这是前台设置操作，不能混在纯后台任务里。不要为了编译关闭用户正在使用的面板。

由用户在面板选择目标。只读用“授权只读”。填写和点击需要勾选对应项后“授权操作”。首次可用“打开演示”，检查选中 WinBack Demo。保持面板打开，目标不要最小化，切回无关程序后才开始。面板授权最长 30 分钟。只测试 `WB-001` 时不需截图、文字识别、扩展窗口或子会话权限。参见[单窗口步骤](windows.md)。

无 MCP 的纯环境自检可检查项目结构和 `windows\bin\WinBack.exe`，构建后可运行 `.\windows\bin\WinBack.exe doctor`。此命令不选择目标。用户要求检查已授权目标时才用 `probe` 和必要的 `scan`。不要把未运行的探测报告成成功。

## 快速接入

Windows 上用户可直接双击 `windows\Connect-Codex.cmd`，它会在首次使用时编译窗口面板，寻找已安装的 Codex CLI，也可以由用户在本地 Codex 客户端打开项目。升级后关闭旧面板并运行 `windows\Start.cmd` 重新编译。面板的“Codex 指引”提供不含窗口内容的示例提示。

从项目根以 Python 3.11+ 运行 `winback_connect.py` 可检查项目、当前解释器或项目虚拟环境、Codex CLI 和匹配的 MCP 登记。无安装参数时不安装依赖或登记服务。`--target` 仅用于明确指定的目标。用户要求首次安装并登记时可在新项目中用 `python3 winback_connect.py --install --register --allow-app editor=/usr/bin/mousepad --agent-app editor`。Windows 使用 `py -3` 和实际面板映射，例如 `--allow-app notes=main --agent-app notes`。已有虚拟环境不传 `--install`。不要替换现有配置。

启用服务端字段限制、独立本机确认及完整注册方式见项目 `AGENT.md`。若用户只需普通单窗口，无需先登记服务。

## 可选的多窗口与跨软件 MCP

以下命令会改变本地环境或客户端配置。仅在用户要求安装、登记时执行，先在正确的项目根确认版本、路径和 `codex mcp list`。不要覆盖已有环境或同名服务。已有虚拟环境请先核实用途。示例要求 Python 3.11+，一次选择与本机平台相符的一组。服务用本机标准输入输出通信，不开放 HTTP 端口。客户端和所用模型仍可能看到任务数据。

**Windows PowerShell**。为 `main` 面板登记一个别名 `notes`。面板仍需用户授权。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-mcp.txt
codex mcp add winback -- "$PWD\.venv\Scripts\python.exe" "$PWD\winback_mcp.py" --allow-app notes=main --agent-app notes
```

如需两个应用，先由用户在主面板另开 `docs` 面板并授权。在登记命令末尾再加 `--allow-app docs=docs --agent-app docs`。若仅需允许按步调用，不加对应的 `--agent-app`。省略所有别名参数则退回单窗口 MCP。

**Linux 本地终端**。示例假设已按项目 `linux/README.md` 准备 Xvfb、D-Bus、窗口管理器、AT-SPI、系统 Python 依赖等，且 `/usr/bin/mousepad` 可用。进程在私有图形会话内运行，仍有本机普通用户的文件与网络权限，仅允许可信应用。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-mcp.txt
codex mcp add winback -- "$PWD/.venv/bin/python" "$PWD/winback_mcp.py" --allow-app editor=/usr/bin/mousepad --agent-app editor
```

登记后用 `codex mcp get winback` 核对本机启动参数，避免转发配置中的敏感信息。重开本地会话，用 `$winback 只检查当前服务状态，不启动应用` 验证。若用户要求移除这个新登记的服务，先处理仍需保留的工作，再用 `codex mcp remove winback`。项目级 Skill 可单独从项目移出。

## 缺项定位

| 现象 | 建议 |
| --- | --- |
| 能找到 Skill，无法访问 Windows | 确认当前执行器、授权面板和应用在同一台 Windows 的同一活动用户会话，云端或 WSL 不会自动连接 |
| 有 `status`，无 `open` | 现为单窗口或 Linux 预设模式。按需说明 `--allow-app` |
| 有 `open`，无 `goal` | 可以按步操作。专用目标循环需要为相应别名配置 `--agent-app` |
| Windows `installed=false` 或面板拒绝 | 检查编译路径、授权是否过期、面板槽名、前台状态和是否最小化。重新授权后要重新绑定 |
| 目标在前台或策略拒绝 | 暂停。让用户决定何时切回其他程序或修改授权。不要自行切换、降级或提升权限 |
| Linux 依赖缺失 | 看 `worker_imports_ready` 和状态中的工具依赖。注意工作进程固定使用 `/usr/bin/python3` |
| 已发出但未核实 | 只读检查原目标。若不能判断，说明缺少的证据，保留现场，不重复发送 |

更多细节见项目 `MCP.md`、`windows/TASKS.md`、`INTERACTIVE.md`、`TASKS.md` 和 [Codex Skills](https://developers.openai.com/codex/skills/)、[Codex MCP](https://developers.openai.com/codex/mcp/)。
