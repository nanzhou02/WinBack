# 用 MCP 调用 WinBack

**0.6 版本**　推荐先看[快速接入与操作保护](AGENT.md)。原工具名不变。`winback_status({})` 只查环境。`winback_status({"target":"notes"})` 可进一步检查已登记的目标。手动计划可附加 `expect` 和 `timeout_ms`。若返回 `already_satisfied` 不会签发票据。若返回 `approval` 需要用户在客户端外确认。字段受限的会话不提供截图、快捷键、弹窗或导出。

WinBack 使用官方 Python MCP SDK，在本机通过标准输入和输出（stdio）与客户端通信。服务根据操作系统选择适配器，没有 HTTP 端口、模型密钥或任意命令工具。**严格后台模式始终开启**。客户端无法指定主桌面、程序路径、任意 PID、键盘事件、输出目录或打开前台回退。

按平台配置 [Windows 多窗口授权](windows/TASKS.md)或 [Linux 通用会话](INTERACTIVE.md)，再用[跨软件任务](TASKS.md)提交目标、权限和验收条件。省略 `--allow-app` 时保留原有 Windows 单窗口和 Linux 预设任务接口。

## 安装与连接

从仓库根目录执行。请使用普通用户。服务需要 Python 3.11 或更高版本，实测为 3.13。MCP 的虚拟环境只隔离 Python 依赖，无需运行虚拟机。

**Windows**　安装 Python 和 .NET Framework 4.8。先关闭旧版 WinBack，再运行下列 PowerShell 命令。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-mcp.txt
.\windows\Start.cmd
codex mcp add winback -- "$PWD\.venv\Scripts\python.exe" "$PWD\winback_mcp.py"
```

以上命令注册单窗口服务。使用多步任务时，按 [Windows 面板配置](windows/TASKS.md)准备命名面板，用下面的注册命令替换最后一行。`main` 和 `docs` 分别是用户在本机打开的两个授权面板名。保持面板开启，选择目标后切回其他应用。请关闭旧面板并重新构建本机程序，新版授权格式与旧版不兼容。

```powershell
codex mcp add winback -- "$PWD\.venv\Scripts\python.exe" "$PWD\winback_mcp.py" `
  --allow-app input=main --agent-app input `
  --allow-app notes=docs --agent-app notes --export-app notes
```

`--command-target "notes:find=#Find"` 等命令映射需要相应的 `--shortcut-app`。截图需要面板授权和 `--visual-app`。填写、点击和扩展窗口权限由面板独立控制。服务不会远程安装设备驱动、开启远程桌面或授予自己权限。

**Linux**　按 [Linux 说明](linux/README.md) 安装图形应用、Xvfb、OCR、Python GI、Xlib 和 PIL。Debian 如缺少 venv，可安装 `python3-venv`。MCP 服务和图形工作进程使用不同的解释器，后者固定为 `/usr/bin/python3`。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-mcp.txt
codex mcp add winback -- "$PWD/.venv/bin/python" "$PWD/winback_mcp.py"
```

没有 Codex CLI 时，可在支持 stdio 的客户端中注册相同的可执行文件和参数。以仓库解压到 `C:\Tools\WinBack` 为例，合并以下字段到 Claude Desktop 等客户端的配置中，保留其他服务。

```json
{
  "mcpServers": {
    "winback": {
      "command": "C:\\Tools\\WinBack\\.venv\\Scripts\\python.exe",
      "args": ["C:\\Tools\\WinBack\\winback_mcp.py"]
    }
  }
}
```

Cursor、Claude Code 等可使用相同的 stdio 启动方式。重启客户端或打开新会话，先调用 `winback_status`。连接配置仅供参考，联测使用官方 SDK 客户端。

## 工具与边界

| 工具 | 用途 | 约束 |
| --- | --- | --- |
| `winback_status` | 查询平台、应用和启动依赖 | 有任务时返回 `active_goal`。采样或操作正在进行时只给出 `busy:true` 和简要进度，不额外访问界面 |
| `winback_open` | Linux 新开私有应用，Windows 绑定面板选择 | 要求本机配置 `--allow-app`，返回 `observation.session`。同时保留现有会话需传 `alongside:true` |
| `winback_windows` | 查看当前会话的窗口、活动状态和父子关系 | 只列授权范围内的窗口。使用 `switch` 计划切换普通窗口，Windows 仅切换逻辑选择 |
| `winback_goal` | 启动带 `scope` 和可选 `checks` 的多步任务 | 需要 `--agent-app`。可用 `sampling` 或 `client` 模式，范围内动作直接执行。缺少业务验收的写入需复核 |
| `winback_advance` | 客户端提交一个决策，获取更新的状态 | 仅 `client` 模式，需最新的一次性 `turn` |
| `winback_stop` | 停止后续自动动作，保留交互会话 | 参数为 `{}`，不会撤销已发出的请求 |
| `winback_observe` | 检查当前界面、读值或请求画面 | 提供 `session`，读值加 `ref`，画面加 `visual:true` 并需本机额外授权。会话模式会把图像交给客户端 |
| `winback_close` | 关闭会话并丢弃待执行计划 | Linux 丢弃临时目录和未保存的工作。Windows 解除绑定，保留用户的应用 |
| `winback_probe` | 探测实时能力，支持可选 `label` | Linux 传 `app`，新开临时实例。Windows 会话模式传 `app` 查询已授权面板，单窗口模式省略 `app` |
| `winback_plan` | 对一个动作或任务生成计划 | 成功后返回一次性 `ticket`。会话模式传入 `session`，在原窗口重新探测。Linux 旧任务会打开独立样例并保存诊断截图 |
| `winback_execute` | 只用 `ticket` 执行原计划 | 参数留在服务端，提交前消费凭据。失败时不会重试或改走前台 |
| `winback_cancel` | 放弃尚未使用的 `ticket` | 不能撤回已提交的动作 |
| `winback_observe`（Windows 单窗口接口） | 按授权执行 `scan`、`read`、`vision`、`preview` | `read` 还需 `key`。预览仅保存本地 PNG，使用前应获准 |

每个服务进程串行执行操作，运行中的规划任务仍可接收停止信号。通过参数校验的新计划取代旧计划，凭据有效期为 60 秒，服务重启后失效。Windows 还受原生命令的凭据时限和面板授权约束。请在 AI 客户端保留执行审批，特别是 `winback_goal` 的目标与权限。敏感操作、应用自己提示的授权和最终业务结果需要单独核实。

Windows 主桌面计划会列出 `route` 和实际执行接口 `provider`。`uia` 与 `ocr-uia` 的控件动作要求对应的 `LegacyIAccessible` 接口。受限的 `win32-edit` 只用于明确的标准多行编辑框。`weixin-button` 只用于[微信 4.2.2.13 登录页导航](tests/WEIXIN.md)。它从 UIA 控件取得位置，向已授权窗口发送一对定向消息，并核实页面切换。更新时关闭旧面板并重新运行 `windows\Start.cmd`。参见[实测结果和应用限制](tests/WINDOWS.md)。

### Linux 预设任务示例

可直接让客户端执行以下指令。

> 先调用 winback_status 和 winback_probe 检查 mate-calc。用 winback_plan 规划 37 乘 19。确认计划在私有显示会话里通过 AT-SPI 按键，再调用 winback_execute。检查显示值和 ocr_confirmed。任何一步失败都停下，不能使用其他键鼠工具代替。

对应的 MCP 工具参数如下。每行是一次工具的输入，最后一行替换为本次服务返回的票据。

| 工具 | 参数 |
| --- | --- |
| `winback_status` | `{}` |
| `winback_probe` | `{"app":"mate-calc","label":"multiply"}` |
| `winback_plan` | `{"op":"multiply","a":37,"b":19}` |
| `winback_execute` | `{"ticket":"<上一步的 ticket>"}` |

另外三种任务见 [JSON 示例](linux/examples)。计划本身会探测，无需强制先手动探测。执行时另开一个全新私有实例，重新验证控件与图像，不复用旧坐标。计划的 `route` 表示第一个动作的执行方式。文件管理器即使通过控件进入目录，新建对话框仍会用隔离键盘，计划中 `private_key_or_pointer_input` 会为真。执行会核验实际产物。计算器的答案以逐步控件读数为准，`ocr_confirmed` 额外报告是否得到图像佐证。

服务默认在 `~/.local/share/WinBack/runs` 下为每次诊断或执行单独建目录，可由用户在启动命令后添加 `--output-root /absolute/path`。输出路径由 `probe.output`、`plan.probe.output` 或 `result.output` 返回。截图、日志和文件可能含有隐私信息，请按需清理。

**扩展只读探测**　Linux 用户可在服务启动参数中显式加入 `--probe-app extra=/usr/bin/xfce4-about`，然后调用 `winback_probe` 并传入 `{"app":"extra"}`。别名不可覆盖内置程序，不接受启动参数。此功能仅为诊断。探测时禁止发送 AT-SPI 写入和 XTEST 输入，但会启动软件、读取 UI 元数据及截图。只注册信任的、可单独启动的程序。单实例程序可能自行联系已运行的实例。私有 Xvfb、临时 HOME 和 D-Bus 无法限制同一用户的文件权限、网络或资源消耗。

### Windows 单窗口示例

在面板授权演示窗口后，先使用 `winback_probe({})` 观察聚合能力。再以 `{"view":"scan"}` 调用 `winback_observe`。确认目标后依次规划 `{"op":"set","target":"#Query","text":"WB-001"}` 和 `{"op":"click","target":"#Search"}`，每一步各执行一次并检查结果。不要在工具参数中传递密码或令牌，原生命令参数可能被本机进程查看。

- `foreground.allowed`、`canAct` 和 `uia.eligible` 表示本次探测到的条件。可用性检查不能保证目标响应。无标签的 `probe` 不抓图，`captureCandidate` 只说明前提满足。按标签查找时，若控件不足，可能会在窗口识别授权内执行 OCR。
- 主桌面拒绝向当前前台进程写入，不接受调用方指定的点击坐标。`point` 和 `drag` 只能在另行授权的子会话中进行。子会话失效时会停止。
- `submitted:true` 表示动作已发出。单窗口模式返回 `verified:false`。多应用会话会核实写入、选中、开关、逻辑选择和导出，普通点击仍要再次观察结果。遇到 `maybe_submitted:true` 不要重放。控件提供程序可能自行切换焦点或弹窗，轮询无法保证发现一切瞬时变化。

## 复核与重跑

- [验收、等待、多窗口和前台输入回归](tests/P0.md)
- [MCP 实测及前台输入记录](tests/README.md)
- [Windows 命令与授权](windows/LOCAL_AI.md)
- [开源实现参考](RELATED.md)
