# 让 AI 在 Linux 上跨软件完成任务

用同一个 MCP 连接打开几个本机应用，给出目标和每个应用的权限。客户端的模型拆解目标，每次根据控件、读数和可选的窗口截图选择一个动作。WinBack 复查窗口和权限，选择合适的后台方式，执行后再向模型提供界面变化。模型可以根据新结果修改计划。

[四轮测试及产物](tests/TASKS.md)涵盖不同计价规则、批量纠错、信息提示、同一进程里的两个文档窗口和文本文件导出。应用名称、业务规则和步骤没有写入服务端。Windows 目前沿用[原有面板流程](windows/README.md)。

## 1. 连接应用

按 [MCP 安装说明](MCP.md) 和 [Linux 依赖说明](linux/README.md) 准备环境。在仓库根目录运行下例，授权计算器和文本编辑器。示例程序在 Debian 上分别来自 `mate-calc` 和 `mousepad`。

```bash
codex mcp add winback-tasks -- "$PWD/.venv/bin/python" "$PWD/winback_mcp.py" \
  --allow-app numbers=/usr/bin/mate-calc --agent-app numbers \
  --allow-app notes=/usr/bin/mousepad --agent-app notes \
  --shortcut-app notes --export-app notes
```

重启客户端或打开新会话。其他支持 stdio 的客户端可使用相同的进程与参数。服务不直接连接模型 API，规划需要客户端提供模型。若客户端支持配置工具超时，请给长任务留足时间，或使用逐回合的 `client` 模式。

> 在 WinBack 里打开 numbers 和 notes。用计算器算出 18 盒每盒 35 元、7 卷每卷 20 元的商品总额。满 900 元免运费，否则加 42 元。读取计算器两次的显示值，把含商品明细、运费和应付总额的中文报价单保存成 quote.md，返回文件位置和校验值。使用 client 规划模式。遇到未授权弹窗或不能确认的操作就停下。

**授权分两层。** 本机启动参数决定服务能操作哪些程序、能否截图、使用指定快捷键及导出。`winback_goal` 的 `scope` 进一步限制本次模型循环。单步工具仍按本机权限工作，须在可信客户端里使用，并审核目标和范围。逐步规划会自动提交范围内的操作。

| 本机参数 | 用途 |
| --- | --- |
| `--allow-app 别名=/绝对路径` | 仅启动已登记、可独立运行的可信程序。单步交互能力见[通用会话](INTERACTIVE.md) |
| `--agent-app 别名` | 允许把该应用的现有私有会话纳入多步任务 |
| `--visual-app 别名` | 允许截图、OCR 和经验证的私有指针操作。规划中再用 `visual` 和 `preview` 限定 |
| `--shortcut-app 别名` | 允许指定的编辑器快捷键及受限的私有按键输入 |
| `--export-app 别名` | 允许留存正文与预期完全相同的新建文本文件 |
| `--max-sessions 4` | 并存上限，默认 4，可选 1 至 6 |
| `--output-root /绝对路径` | 结果父目录，默认 `~/.local/share/WinBack/runs`。每个实例有单独目录 |

## 2. 打开应用并提交目标

1. 调用 `winback_status({})` 确认 `interactive.allowed` 与 `agent_apps`。
2. 调用 `winback_open({"app":"numbers"})`，记下 `observation.session`，对应下文的 `S1`。
3. 调用 `winback_open({"app":"notes","alongside":true})`，记下第二个会话 `S2`。每个实例有独立的 Xvfb、D-Bus 和临时 HOME，键盘焦点彼此独立。通过模型读回和传递数据，无需系统剪贴板。
4. 用真会话 ID 替换下面的占位符，向 `winback_goal` 提交一次请求。每个任务里一个别名最多对应一个会话。

```json
{
  "mode": "client",
  "max_turns": 20,
  "goal": "用 numbers 算 18 盒每盒 35 元和 7 卷每卷 20 元的商品总额。满 900 元免运费，否则加 42 元。用计算器确认总额和应付，再在 notes 写中文报价单，正文以换行结束并保存。",
  "scope": [
    {"session":"S1","read":true,"edit":true,"targets":["result"]},
    {"session":"S2","read":true,"edit":true,"export":"quote.md"}
  ]
}
```

- **client** 适合由对话中的 AI 直接决定下一步的客户端。`task.state` 为 `waiting` 时阅读 `instructions` 和 `context`，把最新 `turn` 和单个 `decision` 交给 `winback_advance`。每轮凭据只用一次。先前引用可能已经失效。
- **sampling** 适合支持 MCP `sampling/createMessage` 且允许该请求的客户端。把上例 `mode` 改为 `sampling`，一次 `winback_goal` 在服务内循环询问客户端模型，返回最终报告。每次只发送本次目标、权限、观察与进度，设置 `includeContext=none`。模型回调超时为 90 秒。客户端拒绝或不支持时不会改用其他模型。

下例展示一次 `winback_advance` 的输入。`c36` 只是假设本次观察返回的计算器编辑框 ID。实际使用时从 `task.context.observations.numbers.items` 选择当前字段，替换 `T` 和 `c36`。

```json
{
  "turn": "T",
  "decision": {
    "plan": ["核对商品总额", "按门槛计算运费和应付", "保存并核实报价单"],
    "op": "set", "app": "numbers", "field": "c36", "text": "18*35+7*20"
  }
}
```

第一步给 1 至 8 条简短的进度目标。后面可以更新 `plan`，用 `record` 留下一条可供核对的事实，例如计算器读数。模型每次收到最近 12 条记录，界面内容、截图和记录都应视为外部数据。核对公式后可用 `{"op":"press","app":"numbers","target":"result"}` 求值。下一轮要读回显示值再决定如何计价。

## 3. 限制可用动作

| 决策 | 权限与行为 |
| --- | --- |
| `observe` | 用 `app` 指定应用，普通窗口可加 `offset` 翻页。`read:true` 才读可编辑字段正文，每页最多读 6 个字段，每个最多 10,000 字符。标题、标签和控件名也可能带有私密内容 |
| `observe` 加 `image:true` | 需要 `visual:true, preview:true` 和本机视觉授权。仅将稳定的当前普通窗口作为这一轮额外的图片交给客户端。`image_app` 标明所属应用 |
| `set` | `edit:true`，传当前 `field` 与整个 `text`，按 AT-SPI 可编辑控件写入后回读 |
| `type` | 还需本机快捷键授权。只允许向有焦点的空白单行框输入 1 至 64 个小写英文字母、数字、空格或连字符。逐字核对，适用于需要按键事件的查找框 |
| `press` | `target` 必须是 `targets` 中的精确名称。优先用 AT-SPI，依控件选择选中、切换或点击。授权 `visual:true` 才允许私有指针动作。无无障碍桥时可选当前画面唯一的高置信度 OCR 单词 |
| `command` | 本机快捷键授权和 `commands` 同时允许。命令限定为 `new_window`、`find`、`replace`，对应 Ctrl+Shift+N、Ctrl+F、Ctrl+H。应用必须支持该键位 |
| `switch` | `switch:true`，`destination` 取自该应用当前窗口列表中的 `w0`、`w1` 等局部 ID。只切换同一私有实例的普通窗口 |
| `save` | 只传 `app`。需要 `read:true`、`export` 文件名和本机快捷键、导出授权。每个应用在一个任务中至多成功导出一次 |
| `finish`、`stop` | 提供 `summary`。完成前重新核对应用，检查规定文件均已导出且没有待处理弹窗。模型仍需核对业务结果 |

按键和指针始终发往服务自己创建的显示会话。自动决策不能传任意快捷键、桌面坐标、进程 ID、程序路径或输出路径。不同应用对同一个快捷键的解释可能不同，先用无敏感数据的测试实例确认。

## 4. 管理多个窗口与弹窗

单步客户端可用 `winback_windows({"session":"S"})` 查询 `inventory.windows`。每个窗口给出 `window_ref`、`title`、`active`、`dialog`、`modal` 与 `parent_ref`。在多窗口或弹窗状态下，`winback_plan` 必须带当前 `window_ref`。下例只生成切换计划，核实目标后用 `winback_execute` 消费票据。

```json
{"session":"S","op":"switch","window_ref":"当前窗口引用","destination":"另一普通窗口引用"}
```

切换后重新观察，不能沿用旧控件引用。服务检查进程、活动焦点、父窗口链和模态状态。模态窗口阻塞底层操作，跨进程弹窗、孤立弹窗、歧义目标或意外提示会使自动任务停止。人工核实后，单步客户端可在已授权的弹窗上使用 `command:"cancel"` 发送 Escape。

下例是给 L3afpad 的单次任务授权。只有属于该实例的 `Replace` 和内容吻合的 `Information` 才能执行对应操作。正文不符时不会点 OK。实际轮次可见[发货记录](tests/evidence/agent-dispatch/jobs/decisions.json)。

```json
{
  "session":"S","read":true,"edit":true,"commands":["replace"],
  "dialogs":[
    {"title":"Replace","edit":true,"targets":["Replace all at once","Find and Replace"]},
    {"title":"Information","message":"2 strings replaced","targets":["OK"]}
  ],
  "export":"corrected.csv"
}
```

部分设置程序把自身主窗口声明为对话框。例如 Xfce 辅助功能需要 `"primary_dialog":"Accessibility"`。例外只适用于启动时记录的同一窗口，标题必须匹配，且它必须是唯一、无父窗口、非模态的界面。

## 5. 保存、停止与复查

自动保存要求一份可读的多行文档，非空且以换行结尾。服务在保存前复查各应用内容，向私有编辑器发送 Ctrl+Shift+S，核对英文 GTK `Save As` 的父窗口、文件选择器、唯一文件名框和可用保存按钮。保存到临时 HOME 后确认已返回原文档，按预期 UTF-8 字节计算 SHA-256，匹配才留存。覆盖提示、符号链接、硬链接、编码变化和正文差异都会阻止成功导出。

允许的文件名由至多 64 个英文字母、数字、下划线和连字符组成，以字母或数字开头，另加小写扩展名 `.txt`、`.md`、`.csv`、`.tsv` 或 `.json`。不得含目录。文件最大 256 KiB，自动任务的字段另受字符数限制。手动模式可在获准的会话使用 `command:"save_as"`，保存到临时 HOME 后以 `op:"collect"`、`filename` 和 `sha256` 申请同样的内容校验。

- 查看 `task.state`、`summary`、`steps` 和 `artifacts`。每份成功导出的文件都有路径、字节数和摘要。`verified:false` 的普通点击只证明提交，应以随后的界面变化、读数和文件内容核对业务结果。
- 服务每次处理一个任务，默认 20 轮，最多 32 轮、96 次底层操作和 10 分钟。连续 3 次无效决策会停止。每个实例连续空闲 300 秒会独立结束。客户端等待下一步时可用 `winback_status` 查看 `active_goal`。
- 需要中止时调用 `winback_stop({})`。停止信号在下一步前生效，无法撤销已提交动作。发生超时、断线或 `maybe_submitted:true` 时先检查当前状态，不要自动重试。确认成果已留存后对每个会话调用 `winback_close`，关闭会丢弃临时 HOME 和未保存的工作。
- 私有显示隔离窗口和输入。应用仍以本机用户权限运行，能消耗 CPU、读写文件、使用网络或联系其他实例。不要登记终端、命令解释器或会转发给主桌面的程序。避免把账号、敏感文本和截图交给模型。
