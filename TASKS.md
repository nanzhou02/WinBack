# 让 AI 在 Windows 和 Linux 上跨软件完成任务

用同一个 MCP 连接打开几个本机应用，给出目标和每个应用的权限。客户端的模型拆解目标，每次根据控件、读数和可选的窗口截图选择一个动作。WinBack 复查窗口和权限，选择合适的后台方式，执行后再向模型提供界面变化。模型可以根据新结果修改计划。

Linux 使用新的私有应用实例。Windows 绑定已打开的获授权窗口，详见 [Windows 面板和后台任务](windows/TASKS.md)。两端共用相同的目标、决策、等待、验收及停止接口。真实应用联测见[分项回归](tests/P0.md)和[初版四轮测试及产物](tests/TASKS.md)。

**0.6 版本**　[本机策略与字段范围](AGENT.md)可把可读和可写字段限定为明确的控件集合。受限任务只开放单个语义窗口。模型不能在目标循环内批准敏感操作。此类操作会在提交前停止。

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
4. 用真会话 ID 替换下面的占位符，向 `winback_goal` 提交一次请求。每个任务角色绑定一个独立会话。同一别名的多个实例可以在 `scope` 中分别指定 `"alias":"original"` 和 `"alias":"copy"`，不能冒用其他已登记的别名。决策和验收都使用任务内角色。

```json
{
  "mode": "client",
  "max_turns": 20,
  "goal": "用 numbers 算 18 盒每盒 35 元和 7 卷每卷 20 元的商品总额。满 900 元免运费，否则加 42 元。用计算器确认总额和应付，再在 notes 写中文报价单，正文以换行结束并保存。",
  "scope": [
    {"session":"S1","read":true,"edit":true,"targets":["result"]},
    {"session":"S2","read":true,"edit":true,"export":"quote.md"}
  ],
  "checks": [
    {"app":"numbers","source":"field","role":"editbar","equals":"812"},
    {"app":"notes","source":"export","contains":"商品合计 770 元"},
    {"app":"notes","source":"export","contains":"运费 42 元"},
    {"app":"notes","source":"export","contains":"应付 812 元"},
    {"app":"notes","source":"export","contains_field":{"app":"numbers","role":"editbar"}}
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
| `observe` | 普通窗口用 `offset` 翻页。`read:true` 才读支持的只读和可编辑字段正文，每页自动读取前 6 个。传 `field` 可额外读取当前页指定字段。可按 `next_text_offset` 传 `text_offset` 分段读取，每段最多 10,000 字符，底层读取上限 65,536。标题和控件名仍可能含隐私 |
| `wait` | 在当前页只读轮询 `until`。默认 5 秒，`timeout_ms` 可指定 100 至 15,000 毫秒。单次底层读取有独立超时 |
| `observe` 加 `image:true` | 需要 `visual:true, preview:true` 和本机视觉授权。仅将稳定的当前普通窗口作为这一轮额外的图片交给客户端。`image_app` 标明所属应用 |
| `set` | `edit:true`，传当前 `field` 与整个 `text`，使用 AT-SPI 或 UIA 写入后回读 |
| `type` | 仅 Linux 私有会话。还需本机快捷键授权。只允许向有焦点的空白单行框输入 1 至 64 个小写英文字母、数字、空格或连字符，逐字核对 |
| `press` | `target` 必须是 `targets` 中的精确名称。优先按控件能力选择选中、切换或点击。视觉路由还需要 `visual:true` 和本机许可 |
| `command` | 本机授权和 `commands` 同时允许。`new_window`、`find`、`replace` 在 Linux 对应 Ctrl+Shift+N、Ctrl+F、Ctrl+H，在 Windows 对应所有者映射的 UIA 控件 |
| `switch` | `switch:true`，`destination` 取自该应用当前窗口列表中的 `w0`、`w1` 等局部 ID。允许在已核实的窗口间往返。Windows 仅切换服务端选择 |
| `save` | 只传 `app`。需要 `read:true`、`export` 文件名和本机导出授权。Linux 另需快捷键权限。每个任务角色至多成功导出一次 |
| `finish`、`stop` | 提供 `summary`。完成前重新读取结果。单独的模型声明不能通过业务验收 |

自动决策不能传任意快捷键、桌面坐标、进程 ID、程序路径或输出路径。不同应用对同一个快捷键的解释可能不同，先用无敏感数据的测试实例确认。

### 等待和验收

在 `press`、`set`、`type`、`switch` 或 `command` 上加 `until` 可以等待某个具体结果。若结果已经存在，服务会要求重新评估，避免多发一次。未确认的动作只重新观察同一页；发生窗口切换时重新核对弹窗归属。结果不明时停止，绝不重发动作。单独的 `wait` 不发出动作，可以等待已经触发的变化。

```json
{"op":"press","app":"panel","target":"Refresh","until":{"source":"field","name":"Result","equals":"Loaded 17 / 1"},"timeout_ms":8000}
```

`checks` 由调用方在 `winback_goal` 中一次声明，最多 32 项，后续决策无权修改。每项指定 `app`、`source` 和一个判断。`until` 使用当前应用和相同的界面条件，不支持文件或跨应用比较。

| 来源 | 判断 |
| --- | --- |
| `field` | 用 `field`、`name`、`role` 任意组合定位当前页唯一字段。`equals` 或 `contains` 核对授权读回的完整值 |
| `document` | 当前页必须覆盖全部控件，且恰有一个可读多行字段。支持文本与 CSV 判断 |
| `export` | 计划保存前按完整原文预检，完成前按导出文件字节、摘要和正文复核。支持 `equals`、`contains`、`csv_rows` 和 `csv_count` |
| `control` | 用 `name` 或 `role` 定位，核对 `enabled`、`checked`、`selected` 或 `present`。仅在完整可访问的控件页上判定缺失 |
| `window`、`ocr` | 核对活动标题是否相同或包含指定内容，或要求 OCR 中某个单词精确且唯一 |

`field`、`document`、`export` 还支持 `equals_field` 或 `contains_field`，从指定任务角色的唯一字段读取比较值。纯数字匹配区分 `17`、`117`、`−17` 和 `17.5`。CSV 首行为唯一的非空列名，`csv_rows` 不计表头。下面两项核对总行数及满足条件的行数。

```json
[
  {"app":"source","source":"export","csv_rows":4},
  {"app":"source","source":"export","csv_count":{"column":"status","value":"ready","count":3}}
]
```

验收项只证明写明的条件。`contains` 不排除文档里还出现相反数字，关键数值应尽量使用精确字段、完整内容或独立复算。缺少验收条件的写入和未覆盖的导出返回 `needs_review`。限定只读的查询可以零动作完成，`verification.sources` 提供来源、摘要和节选。`summary` 报告服务实际核实的范围，`model_summary` 仅作模型原话参考。

## 4. 管理多个窗口与弹窗

单步客户端可用 `winback_windows({"session":"S"})` 查询 `inventory.windows`。每个窗口给出 `window_ref`、`title`、`active`、`dialog`、`modal` 与 `parent_ref`。在多窗口或弹窗状态下，`winback_plan` 必须带当前 `window_ref`。下例只生成切换计划，核实目标后用 `winback_execute` 消费票据。

```json
{"session":"S","op":"switch","window_ref":"当前窗口引用","destination":"另一普通窗口引用"}
```

切换后重新观察，不能沿用旧控件引用。服务检查进程、焦点策略、父窗口链和模态状态。弹窗阻塞底层操作，跨进程弹窗、孤立弹窗、歧义目标或意外提示会使自动任务停止。人工核实后，单步客户端可在已授权的弹窗上使用 `command:"cancel"`。Linux 在私有显示发送 Escape，Windows 仅可调用面板所有者映射的明确控件。Windows 的弹窗授权还需要面板勾选“允许所属模态弹窗”，父窗口已禁用，且可见文本提示和任务声明一致。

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

自动保存要求一份可读的多行文档，非空且以换行结尾。保存前复查各应用内容及声明的正文与文件验收项。导出只创建新文件，完成前重新读取并比较大小、SHA-256 和所需业务条件。

- **Linux**　向私有编辑器发送 Ctrl+Shift+S，核对英文 GTK `Save As` 的父窗口、文件选择器、唯一文件名框和可用保存按钮。连续两次核对字段、路径和按钮后只点一次。等待返回原文档且临时 HOME 中出现完全一致的 UTF-8 文件，匹配才留存。覆盖提示、符号链接、硬链接、编码变化和正文差异都会阻止成功导出。
- **Windows**　再次读取同一 UIA 文档，统一 CRLF 为 LF，在输出根目录下创建新的 UTF-8 文本副本。不会触发编辑器的原生保存，也不处理 Office 专有文件格式。原应用中的改动仍可能处于未保存状态。

允许的文件名由至多 64 个英文字母、数字、下划线和连字符组成，以字母或数字开头，另加小写扩展名 `.txt`、`.md`、`.csv`、`.tsv` 或 `.json`。不得含目录。文件最大 256 KiB，自动任务的字段另受字符数限制。单步模式传 `op:"collect"`、`filename` 和 `sha256` 申请同样的内容校验。Linux 需先在获准的会话使用 `command:"save_as"` 保存到临时 HOME。

- 查看 `task.state`、`summary`、`steps` 和 `artifacts`。每份成功导出的文件都有路径、字节数和摘要。`verified:false` 的普通点击只证明提交，应以随后的界面变化、读数和文件内容核对业务结果。
- 服务每次处理一个任务，默认 20 轮，最多 32 轮、96 次底层操作和 10 分钟。连续 3 次无效决策会停止。Linux 每个实例空闲 300 秒会独立结束。Windows 面板授权最多 30 分钟。用 `winback_status` 查看 `active_goal`，模型采样过程中也可以读取简要进度。
- 需要中止时调用 `winback_stop({})`。停止信号在下一步前生效，无法撤销已提交动作。采样期间先返回停止请求确认，最终报告随原调用返回。发生超时、断线或 `maybe_submitted:true` 时先检查当前状态，不要自动重试。确认成果已留存后对每个会话调用 `winback_close`。Linux 会丢弃临时 HOME 和未保存的工作，Windows 只解除服务绑定，本机授权需在面板另行停止。
- 私有显示隔离窗口和输入。应用仍以本机用户权限运行，能消耗 CPU、读写文件、使用网络或联系其他实例。不要登记终端、命令解释器或会转发给主桌面的程序。避免把账号、敏感文本和截图交给模型。
