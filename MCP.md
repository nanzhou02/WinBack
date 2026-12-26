# 用 MCP 调用 WinBack

WinBack 使用官方 Python MCP SDK，在本机通过标准输入和输出（stdio）与客户端通信。服务根据操作系统选择适配器，没有 HTTP 端口、模型密钥或任意命令工具。**严格后台模式始终开启**。客户端无法指定主桌面、程序路径、任意 PID、键盘事件、输出目录或打开前台回退。

在 Linux 上连续操作没有预设任务的软件，请看[通用会话与授权](INTERACTIVE.md)。让客户端模型自主拆解目标并在多个应用间执行，请看[跨软件任务](TASKS.md)。如果省略 `--allow-app`，只会开放原有任务与诊断工具。

## 安装与连接

从仓库根目录执行。请使用普通用户。服务需要 Python 3.11 或更高版本，实测为 3.13。MCP 的虚拟环境只隔离 Python 依赖，无需运行虚拟机。

**Windows**　安装 Python 和 .NET Framework 4.8。先关闭旧版 WinBack，再运行下列 PowerShell 命令。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-mcp.txt
.\windows\Start.cmd
codex mcp add winback -- "$PWD\.venv\Scripts\python.exe" "$PWD\winback_mcp.py"
```

在本机面板授权一个测试窗口，把前台切回其他应用。[窗口和子会话授权说明](windows/README.md)。旧版二进制不能通过新版探测。服务不会从客户端远程安装设备驱动、开启远程桌面或授予自己权限。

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
| `winback_status` | 查询平台、应用和启动依赖 | Linux 还检查系统 Python 的模块导入。已安装不等于可以执行任务 |
| `winback_open` | Linux 打开授权应用并扫描控件 | 仅在本机配置了交互授权时提供，返回 `observation.session` |
| `winback_windows` | 查看某会话的窗口、活动状态和父子关系 | 只列自己启动的同进程窗口。使用 `switch` 计划切换普通窗口 |
| `winback_goal` | 按授权范围启动 Linux 多步任务 | 需要 `--agent-app`。可用 `sampling` 或 `client` 模式，范围内动作直接执行 |
| `winback_advance` | 客户端提交一个决策，获取更新的状态 | 仅 `client` 模式，需最新的一次性 `turn` |
| `winback_stop` | 停止后续自动动作，保留交互会话 | 参数为 `{}`，不会撤销已发出的请求 |
| `winback_observe` | Linux 检查当前界面、读值或请求画面 | 提供 `session`，读值加 `ref`，画面加 `visual:true` 并需本机额外授权 |
| `winback_close` | Linux 关闭交互会话 | 丢弃待执行计划、临时目录和未保存的操作 |
| `winback_probe` | 探测实时能力，支持可选 `label` | Linux 需要 `app`，新开临时实例。Windows 查询已授权目标，无标签时只返回汇总 |
| `winback_plan` | 对一个动作或任务生成计划 | 成功后返回一次性 `ticket`。Linux 交互模式传入 `session`，在原窗口重新探测。旧任务会打开独立样例并保存诊断截图 |
| `winback_execute` | 只用 `ticket` 执行原计划 | 参数留在服务端，提交前消费凭据。失败时不会重试或改走前台 |
| `winback_cancel` | 放弃尚未使用的 `ticket` | 不能撤回已提交的动作 |
| `winback_observe` | Windows 按授权执行 `scan`、`read`、`vision`、`preview` | `read` 还需 `key`。预览仅保存本地 PNG，使用前应获准 |

每个服务进程串行执行操作，运行中的规划任务仍可接收停止信号。通过参数校验的新计划取代旧计划，凭据有效期为 60 秒，服务重启后失效。Windows 还受原生命令的凭据时限和面板授权约束。请在 AI 客户端保留执行审批，特别是 `winback_goal` 的目标与权限。敏感操作、应用自己提示的授权和最终业务结果需要单独核实。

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

### Windows 示例

在面板授权演示窗口后，先使用 `winback_probe({})` 观察聚合能力。再以 `{"view":"scan"}` 调用 `winback_observe`。确认目标后依次规划 `{"op":"set","target":"#Query","text":"WB-001"}` 和 `{"op":"click","target":"#Search"}`，每一步各执行一次并检查结果。不要在工具参数中传递密码或令牌，原生命令参数可能被本机进程查看。

- `foreground.allowed`、`canAct` 和 `uia.eligible` 表示本次探测到的条件。可用性检查不能保证目标响应。无标签的 `probe` 不抓图，`captureCandidate` 只说明前提满足。按标签查找时，若控件不足，可能会在窗口识别授权内执行 OCR。
- 主桌面拒绝向当前前台进程执行写入，也不在主桌面按坐标点击。坐标操作必须在另行授权的子会话中进行。子会话失效时会停止。
- 客户端拿到 `submitted:true` 表示动作已发出，Windows 返回 `verified:false`，需要再次观察结果。遇到 `maybe_submitted:true` 不要重放。控件提供程序可能自行切换焦点或弹窗，轮询无法保证发现一切瞬时变化。

## 复核与重跑

- [MCP 实测及前台输入记录](tests/README.md)
- [Windows 命令与授权](windows/LOCAL_AI.md)
- [开源实现参考](RELATED.md)
