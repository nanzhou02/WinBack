# Windows 多应用后台任务

适用于本机 Windows 10/11，使用已打开的应用。主桌面通过 UI Automation 操作。目标窗口可以被其他程序遮住，需要保持可见、未最小化且不在前台。先用普通账户和不含敏感信息的测试数据确认兼容性。

## 本机授权

1. 按 [MCP 安装步骤](../MCP.md) 配好 Python，关闭旧面板并重新运行 `windows\Start.cmd`。首次打开的面板名为 `main`。
2. 选择一个来源窗口并授权只读。在面板底部填写另一个授权名，例如 `docs`，点“打开其他授权面板”。在新面板选择编辑器，需要写入时再允许填写和点击。每个面板独立授权，最长 30 分钟。也可以从 `windows` 目录运行 `.\bin\Panel.exe --slot docs`。
3. 核对各项附加授权。切换到其他程序继续工作，保持面板打开。停止授权或关闭对应面板即可阻止后续请求。重新授权后要关闭旧会话并重新绑定。
4. 在仓库根目录用 PowerShell 登记本机 MCP 服务。以下配置只把 `main` 和 `docs` 两个面板分别交给 `input` 和 `notes`。

```powershell
codex mcp add winback-tasks -- "$PWD\.venv\Scripts\python.exe" "$PWD\winback_mcp.py" `
  --allow-app input=main --agent-app input `
  --allow-app notes=docs --agent-app notes --export-app notes
```

同一服务最多同时绑定 6 个会话，默认 4 个。一个授权名仅绑定一次。每个面板可授权同一软件的不同主窗口。会话检查到授权窗口重叠时会停止，单独的附属弹窗不能作为主窗口绑定。没有 `--allow-app` 时保留[原单窗口接口](LOCAL_AI.md)。勾选了扩展窗口权限时，请使用会话接口。

| 附加选项 | 可用范围 |
| --- | --- |
| 允许同类窗口 | 进程、启动时间和窗口类相同的所有可见普通主窗口，包括后续新窗口。可能覆盖其他已打开文档。默认只允许选中的窗口 |
| 允许所属模态弹窗 | 仅跟随父窗口已禁用、直接归属明确、同进程且唯一的模态链，最多四层。拒绝多条阻塞链、跨进程弹窗和非模态附属窗口 |
| 允许标题变化 | 允许同进程、启动时间、句柄和窗口类的目标更新标题，如编辑后增加星号。标题变动会令原计划失效。仅在确认不会切换到敏感文档时使用 |
| 允许窗口识别 | 还须配置 `--visual-app notes`。只针对批准的窗口，图像可能含隐私。窗口无法可靠采集、画面变化、检测到密码框或控件树不完整时停止 |
| 允许子会话点击和拖动 | 仅在[已连接的子会话](README.md)内有效。主面板 `main` 与子面板都须明确授权转发和对应权限。其他命名面板留在主会话。子会话的目标必须在该子桌面前台 |

## 操作与验收

调用 `winback_status` 检查 `interactive.allowed`，再调用 `winback_open({"app":"input"})` 和 `winback_open({"app":"notes","alongside":true})`。只绑定面板已选中的目标。`winback_windows` 的 `active` 表示本会话当前选择，`switch` 只改逻辑选择，不操作系统前台。切换后重新观察。`winback_close` 解除绑定，用户的应用和原有文档保持打开。

单步计划支持 `set`、`click`、`toggle`、`select`、`switch` 和授权后的 `command`、`collect`、`point`、`drag`。优先使用当前 `ref` 或精确控件名，也可指定 `#AutomationId`。控件引用仅限签发它的会话和窗口。`point` 和 `drag` 使用最新预览的 `frame`、`start` 和可选终点 `finish`，仅限单步、获授权的子会话。轨迹采样点必须属于同一个可见控件，画面整体必须匹配。主桌面没有坐标点击、拖动、通用按键或剪贴板输入。

任务支持 [client 和 sampling 两种模式](../TASKS.md)。以下示例假定来源有一个名为 `Amount` 的 UIA 字段，输出编辑器有一个支持 ValuePattern 的多行字段。按实际观察和任务要求设置字段与验收条件。用 `winback_open` 返回的两个 `session` 替换占位符。

```json
{
  "mode": "client",
  "goal": "读取 input 的 Amount，在 notes 中生成总计 17 件的报告，末尾换行。数据不符时停止。",
  "scope": [
    {"session":"S1","read":true},
    {"session":"S2","read":true,"edit":true,"export":"stock.md"}
  ],
  "checks": [
    {"app":"input","source":"field","name":"Amount","equals":"17"},
    {"app":"notes","source":"export","equals":"总计 17 件\n"},
    {"app":"notes","source":"export","contains_field":{"app":"input","name":"Amount"}}
  ]
}
```

- 主桌面的 `uia` 先检查控件语义和状态，再用同一个控件的 `LegacyIAccessible` 接口提交。只有 ValuePattern 的字段未必能在后台写入。`winback_plan` 会先检查实际接口，返回 `provider`。写入后要从相同控件读回。应用只接受键盘事件时，服务会停下。Windows 不使用 Linux 的 `type`。
- `win32-edit` 只供已授权的 Windows 会话对明确选中的多行文本执行 `set`。适用于经典记事本一类只提供 TextPattern 的标准 Unicode `Edit` 直接子控件。写入前核验原文和选区，调用可撤销的 `EM_REPLACESEL`，不经过剪贴板。密码、只读、自绘、RichEdit 和弹窗不走此路径。中途停止时，目标自己的选区可能已经改变。
- 经典微信登录窗口 `WeChat.exe / WeChatLoginWndForPC` 在主桌面强制只读。微信 4.2.2.13 的扫码页与代理设置页各有一个受限导航按钮。`targets` 只列出经授权且现场确认的名称。`weixin-button` 不需要 `visual` 授权。一次点击成功需要收到 `verified=true`，并确认 `page` 是预期的 `proxy` 或 `login`。状态不明时停止，禁止自动重试。见[微信实测与示例](../tests/WEIXIN.md)。
- 窗口命令通过所有者指定的 UIA 按钮或菜单项调用。例如启动时追加 `--shortcut-app notes --command-target "notes:find=#Find"`，任务内再授予 `"commands":["find"]`。命令限 `find`、`replace`、`new_window` 及单步 `cancel`。目标项须可见且唯一。打开新窗口还需“允许同类窗口”，只接受恰好多出一个合格的主窗口。应用可能自行激活窗口，此时会触发停止。
- 自动处理弹窗还需要任务中的 `dialogs` 指定精确标题和操作。Windows 弹窗有文本标签时，必须有唯一且匹配 `message` 的标签。复杂或无法核实的提示请手动处理。操作计划绑定窗口版本和弹窗控件，内容变化要重新检查。
- `save` 从唯一可读的多行文档回读内容，统一 CRLF 为 LF，在 `--output-root` 下的新子目录独占创建 UTF-8 副本，按字节复核。默认目录为 `%USERPROFILE%\WinBack\runs`。此操作保留源应用的未保存状态，不代替 Office 原生格式保存，也不会覆盖现有文件。
- 主桌面前台程序从 A 切换到无关的 B 可以继续。授权程序的任一窗口成为前台、前台身份不明、窗口被最小化、授权过期或出现未知弹窗时会阻止操作。提交期间遇到不安全状态会停止并尝试撤销授权。已提交的动作可能生效，禁止重放。轮询有间隔，无法阻止外部应用自行激活窗口。

## Windows 真机验收

已有 [Windows Server 2022 同桌面实测](../tests/WINDOWS.md)，另有 C# 交叉编译、模拟 UIA 和协议联测。Windows 10、11 的具体应用版本、输入法和显示设置仍需本机验收。

在 `main` 面板打开并重置 WinBack Demo，选择它，勾选“允许填写和点击”，授权操作。保留其他附加权限关闭。用新的文件名运行下列命令。脚本核对程序路径、进程、面板和控件，只对本仓库的 WinBack Demo 交替查询两条虚构记录。不会代替用户选择目标或授权。

```powershell
.\.venv\Scripts\python.exe tests\windows_desktop.py --rounds 5 --stationary --out demo-still.json
.\.venv\Scripts\python.exe tests\windows_desktop.py --rounds 5 --out demo-switch.json
```

每轮前重置演示。看到倒计时提示时切到其他应用。第一轮保持鼠标和剪贴板不动，持续输入已知中文文本。第二轮在两个无关程序间切换、打字和复制粘贴。脚本仅统计前台状态、指针位置变化次数、剪贴板序号变化次数、操作耗时与采样间隔，不读取实际按键或剪贴板内容。手工逐字比对输入与粘贴结果。另开一轮主动接管演示窗口，确认停止，检查是否发生重复提交。

在 Windows 10 和 11 分别使用原生编辑器、浏览器或 Electron、办公软件、自绘应用做非敏感测试。记录版本、UIA 能力、目标及弹窗身份、前台切换、误停、输入错漏、延迟、是否修改了预期字段和导出文件。遇到需要进入前台的应用应停止，记录不兼容的步骤。
