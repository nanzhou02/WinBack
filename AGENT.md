# 让 Codex 在后台操作已授权的应用

第一次使用先打开本机 WinBack 根目录。在 Codex 输入下面这句。

> $winback 检查这台机器的后台操作能力。不要启动应用，不要读取窗口内容。

仓库内置[项目级 Skill](.agents/skills/winback/SKILL.md)。它告诉 Agent 如何探测服务、按当前界面决定下一步，以及何时必须停下。安装 Skill 不会授予桌面权限。运行在云端的 Agent 只能访问它实际连到的机器。

## 选择接入方式

| 需要做什么 | 从哪里开始 |
| --- | --- |
| 在 Windows 体验一次非敏感查询，允许查看整个窗口 | 双击 `windows\Connect-Codex.cmd`，照[首次使用指南](WinBack-Codex.md)手动选中演示窗口并授权。无需安装 Python |
| 需要限制字段、确认敏感操作、自动核实结果或跨应用协作 | 使用下面的本机 MCP 服务。单窗口可以配置 `main`。多窗口先[登记面板](windows/TASKS.md) |
| 在 Linux 给 Agent 一份干净的任务环境 | 准备[图形依赖](linux/README.md)，只登记需要的可信程序。每个实例在独立显示会话启动 |
| 由其他 Agent 接入 | 支持 stdio MCP 即可，使用[服务启动参数](MCP.md)。能读取 Skills 的客户端也可使用 `.agents/skills/winback` |

Windows 面板、编译和首次启动客户端是可见的设置步骤。后台运行阶段不接管主桌面键鼠。Windows 需要用户保持面板打开，并让目标处于后台、未最小化状态。Linux 私有显示会话无法继续编辑另一台机器上已打开的窗口。

### 快速检查和登记

以下命令从项目根目录运行。MCP 需要 Python 3.11+。没有 Python 时，Windows 仍可使用原生单窗口。`winback_connect.py` 默认只检查环境、项目虚拟环境或当前解释器、Codex CLI 和登记情况。`--test-stdio` 另起一次本地标准输入输出连接，初始化协议、列出工具并查询状态后退出，不启动被操作的应用。

`--install` 仅在新副本创建 `.venv` 并安装 `requirements-mcp.txt`。已有虚拟环境时省略它。`--register` 会先测试本地连接，再调用已安装的 Codex CLI 持久登记本机服务并回读配置。同名服务参数不一致或被禁用时停止，不覆盖。注册会使用当前项目的绝对路径，移动项目后需要重新配置。

**Windows PowerShell**　先运行 `.\windows\Start.cmd` 编译本版本。在 Windows 本机登记只允许操作演示字段的单窗口服务。

```powershell
py -3 winback_connect.py
py -3 winback_connect.py --install --register --policy-file .\examples\demo-policy.json
```

**Linux**　下面的登记仅允许从本机启动 Mousepad 私有实例，并允许本次 Agent 在该实例规划多步目标。

```sh
python3 winback_connect.py
python3 winback_connect.py --install --register --allow-app editor=/usr/bin/mousepad --agent-app editor
```

重开本地 Codex 会话，再用 `$winback` 检查实际连接。可以用 `codex mcp get winback` 在本机核对登记。`registration=matching` 表示登记的命令及参数匹配。`local_stdio` 是独立的本地握手结果。当前客户端是否真的接通，仍以它提供的 `winback_status` 为准。若用户决定取消登记，请先保存需要保留的工作，退出相关任务，再运行 `codex mcp remove winback`。面板授权可随时独立撤销。

### 自检能回答什么

- `winback_status({})` 只读环境与忙闲状态，不抓图、不打开应用，也不枚举目标控件。若已有 `active_goal`、`busy` 或待审计划，不要覆盖它。
- 指定任务后可查 `winback_status({"target":"editor"})`。Windows 默认单窗口用 `main`，具名模式用登记的别名。指定 Windows 目标后会核对实际授权和窗口能力，响应只给出状态和下一步建议。`allowed`、工具数量和安装状态都不能证明窗口已经授权。
- 排障时可以用相同服务启动参数执行 `python winback_mcp.py --check` 或 `--check-target main`。Windows 没有 MCP 时可用 `.\windows\bin\WinBack.exe ready` 检查主面板。`doctor` 用于机器环境检查。

| `readiness.state` | 应采取的步骤 |
| --- | --- |
| `not_built`、`missing_dependencies`、`missing_app` | 编译 Windows 组件、补齐 Linux 依赖或检查已登记的可执行文件 |
| `panel_closed`、`not_authorized`、`expired`、`window_changed` | 由本人打开面板、选择正确窗口或重新授权 |
| `foreground`、`unknown_foreground`、`minimized`、`popup`、`wrong_desktop` | 暂停写入，等待本人确认桌面和窗口状态 |
| `read_only` | 只读已授权内容 |
| `probe_required`、`requires_session` | 只探测指定面板。扩展授权需通过具名会话使用 |
| `authorized`、`inspect_session` | 再核对当前窗口、可见控件和计划，不直接提交 |
| `available_to_open`、`recipes_only` | 仅在有任务时按登记范围创建实例，或使用已安装的预设接口 |
| `busy`、`unavailable` | 先查已有任务、待审请求或本地组件版本 |

## 将操作限制到指定字段

本机所有者在服务启动时传入 `--policy-file`。配置文件必须覆盖全部登记别名，无别名的 Windows 单窗口使用 `main`。覆盖不全、重复键、未知选项或不完整选择器将阻止启动。未配置策略时，打开窗口仍可能把整页语义控件交给客户端。处理敏感表单时，应当先配置再打开。

[演示策略](examples/demo-policy.json)只允许读取编号和结果、填写编号并点击“查询”。结果是 UIA 标签，可从最新扫描中的名称核对。Linux 的[离线订单策略](tests/fixtures/order-policy.json)演示了另一种选择器。每条字段权限使用唯一的 `automation_id`，或精确的 `role` 加 `name`。角色和名称应来自可信软件说明或非敏感的本机样例。不要用动态行号、临时 `ref` 或坐标授权。

- `read_fields` 与 `edit_fields` 分别限制读取和写入。`targets` 列出允许操作的按钮名称。启用本机策略后，没列出的能力默认关闭。`confirm` 可指定本机认为需要额外确认的控件名称或标识，不能用来扩大授权。
- `winback_goal.scope` 也支持 `read_fields` 和 `edit_fields`，对应的 `read` 和 `edit` 必须开启。增加任一列表后，未列出的字段读写均关闭。任务只能在本机策略内进一步缩小范围。任务范围在目标开始后生效，不能补救打开窗口时已经披露的内容。
- 受限模式只支持单个完整、非对话框的语义窗口。窗口标题不返回给 Agent，其他字段和名称不进入规划上下文。控件重复、列表不完整或出现其他窗口时停止。禁止图像、OCR、快捷键、切窗、导出和 Linux 预设或诊断任务。单独启动另一个不受限服务会失去这些限制。
- Windows 面板会话会在服务内部检查整个可见控件列表，再按字段权限过滤。普通观察每页 80 项，界面超过一页不会让只授权的字段或单步验收失效。原生扫描仍受 4,096 个节点和深度限制，遇到不完整的树、密码框或授权目标重复时继续拒绝。可用 [Windows 上的 Codex 实测](tests/WINDOWS-AGENT.md) 对照 Office 功能区的例子。
- 策略限制 MCP 对外暴露的数据和操作。界面驱动本身仍须在本地枚举控件元数据。允许查看的字段也可能包含敏感信息。只授权可信应用与明确需要的字段。

## 一次提交，回读验收

手动操作带 `expect` 时，WinBack 会在计划时读取初值，执行前再核对目标与初值，随后最多提交一次。预期条件已满足时不会生成票据。以演示程序为例，核实 `Query` 当前值为 `WB-001` 后，可向 `winback_plan` 提交下面的参数。

```json
{
  "op": "click",
  "target": "#Search",
  "expect": {
    "source": "control",
    "automation_id": "Result",
    "name": "已找到 WB-001",
    "present": true
  },
  "timeout_ms": 5000
}
```

检查返回计划的目标、动作、执行方式以及 `approval`。只有尚未提交、无需确认或已按下文完成独立确认的计划，才把原票据交给 `winback_execute`。使用会话时增加当前 `session` 和 `window_ref`。每个服务进程只有一张有效票据，默认 60 秒，使用一次即失效。可用 `winback_cancel` 放弃。

| `outcome` | 含义 |
| --- | --- |
| `already_satisfied` | 已在当前窗口读到预期结果，没有发出动作 |
| `verified` | 只提交了一次，并在同一绑定窗口重新读到预期状态 |
| `not_submitted` | 本次请求被拒绝。旧票据失效不能证明以前的请求没有执行 |
| `uncertain` | 可能已提交，或提交后未能核实。保留现场，停止重放 |

可验证唯一字段 `field` 或唯一多行文档 `document` 的 `equals`、`contains`，也可验证 `control` 的 `present`、`enabled`、`selected`、`checked` 或 `window` 的标题。字段限制下不以隐藏窗口标题或控件缺失作为证据。只使用稳定的语义选择器。等待时间为 100 至 15000 毫秒，默认 5000 毫秒，期间只做读取。不要用临时 `c3` 编号、OCR 或坐标作为单步条件。无 `expect` 的旧调用保持兼容，`submitted=true` 本身不足以证明业务完成。多步目标仍用 [`checks` 和 `until`](TASKS.md)。

## 敏感动作由本人复核

发送、支付、删除、覆盖等常见中英文按钮会触发额外检查。名称判断有局限，应用特有动作请加到 `confirm` 或用 `--confirm-all`。后者要求对点击、选择、切换控件和命令等激活动作逐次复核，无法明确绑定到语义控件的激活将被阻止。它不覆盖普通字段写入，也不能辨别应用因编辑内容触发的所有副作用。

自主目标遇到需要确认的操作会在提交前停止。默认没有确认通道，手动敏感动作也会被拒绝。如需启用，由用户给服务配置 `--approval-dir`，指定仅本人可访问的现有绝对目录。Linux 使用权限 `0700`，Windows 请使用本人专属、已限制访问的本地目录。请将目录放在项目和共享、同步目录之外。

1. 对一个已知控件单独生成计划。Agent 只向用户说明动作和 `approval.id`，不得申请自行批准、代输入或创建批准文件。
2. 本人检查原应用中的接收人、内容和后果，再在另一个本机交互终端运行 `python winback_confirm.py "审批目录绝对路径" 请求编号`。确认本次操作时输入提示的六位后缀，其他输入表示拒绝。
3. 只有同一服务的 `winback_status({})` 显示原编号为 `approved` 时，才可提交原票据一次。授权过期、视图或可核对的字段变化、控件不明确、可见值无法在授权范围内核对时停止。拒绝或取消后不得自动重试。

请求文件只记录编号、别名、操作、控件标签、字段数和期限。窗口结构及可读值的摘要只保存在服务内存。控件标签也可能带业务信息。独立终端将复核与 MCP 工具分开，无法隔离拥有同一系统账户和任意命令权限的进程。如需抵御不可信 Agent，请在客户端限制其 shell、文件系统和原生程序访问，仅开放受限 MCP 服务。不要让 Agent 直接访问审批目录。发送或支付等外部行为仍需用户明确授权和可核实的业务回执。

[Linux 实测、失败对照与复核方法](tests/CODEX.md)
