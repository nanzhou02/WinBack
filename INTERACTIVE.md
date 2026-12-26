# 让 AI 操作没有预设任务的 Linux 软件

本机用户登记可执行程序。AI 通过 MCP 打开应用，每一步根据真实窗口决定下一步做什么。WinBack 选择执行方式，核对当前窗口，提交单个动作。每个应用实例有独立的 Xvfb 和 D-Bus。可以先填写字段，再读取更新后的列表，最后选中一项。多应用、多窗口、弹窗与自主规划见[跨软件任务](TASKS.md)。

这条路径不使用四个内置任务的名称、坐标或操作顺序。之前的命令行任务仍可单独使用。[五款新软件的验证记录](tests/GENERAL.md)包含两轮前台输入对照。

## 在本机登记软件

按 [MCP 安装说明](MCP.md) 创建仓库根目录的 `.venv`，并准备 [Linux 依赖](linux/README.md)。实际使用只需安装想操作的软件及 Xvfb、Xauth、Xfwm4、D-Bus、GSettings、AT-SPI、系统 Python 的 GI、Xlib 和 PIL。需要文字识别时再安装 Tesseract 与英文数据。

以下示例在 Debian 上授权文本编辑器 L3afpad 和 FLTK Options。相应软件包为 `l3afpad`、`fltk-options`。在仓库根目录执行。若只使用编辑器，可去掉后两项参数。

```bash
codex mcp add winback-general -- "$PWD/.venv/bin/python" "$PWD/winback_mcp.py" \
  --allow-app editor=/usr/bin/l3afpad \
  --allow-app options=/usr/bin/fltk-options \
  --visual-app options
```

其他支持 stdio 的客户端使用相同的解释器、脚本和参数。每项 `--allow-app` 对应一个别名和一个本机可执行文件的绝对路径。换成其他支持独立启动的 GUI 时，只需改注册参数。别名用小写英文开头，最长 40 个字符，可含数字和短横线。避开内置名称和只读别名。客户端不能添加程序、传启动参数或指定已有窗口。

| 本机选择 | AI 能做什么 |
| --- | --- |
| `--probe-app check=/path/to/gui` | 在一次性实例中只读探测。仍可能启动应用并采集截图，不能用该别名打开交互会话 |
| `--allow-app editor=/path/to/gui` | 在独立实例上查控件、读取非密码文本、写入、点击、切换、选择。默认不向客户端返回画面 |
| 再加 `--visual-app editor` | 允许将私有窗口截图和 OCR 文字交给客户端，并允许在私有窗口内按验证过的位置操作 |

只登记可信、可独立启动的应用。交互授权涵盖程序能执行的业务操作，客户端应对发送、删除或提交等动作保留审批。不要把终端或命令解释器作为应用登记。识别结果、控件文本和图片均视为不可信数据。截图和文本可被 AI 客户端转交给模型，避免操作含有密码或隐私数据的界面。

## 给 AI 的示例指令

> 用 WinBack 打开 editor，查找当前窗口可写的多行文本框，写入“本周安排”，重新探测并读回。接着将文本改为两行，第二行写“周五复盘”，再次读回。只在读数完全一致时报告完成。保持窗口打开，遇到歧义或不确定结果就停下，不能另用主桌面的键鼠。

## MCP 交互顺序

客户端对同一个 stdio 服务连续调用。下表中的 `S`、`R`、`T` 分别替换为本轮返回的会话 ID、控件引用、一次性票据。

| 工具 | 输入示例 | 如何使用结果 |
| --- | --- | --- |
| `winback_status` | `{}` | 查询 `interactive.allowed`、当前应用及会话 |
| `winback_open` | `{"app":"editor"}` | 从 `observation.session` 取 S，在 `controls` 中查找 `actions` 含 `set` 的控件，取其 `ref` 作为 R |
| `winback_windows` | `{"session":"S"}` | 检查 `inventory.windows` 和 `active_ref`。有多个窗口或出现弹窗时，后续计划要传当前 `window_ref` |
| `winback_plan` | `{"session":"S","op":"set","ref":"R","text":"本周安排"}` | 核对 `plan.control`、`plan.route`、`plan.action` 和文本长度，取 `ticket` 作为 T |
| `winback_execute` | `{"ticket":"T"}` | 只执行一次。查看 `submitted` 和 `verified` |
| `winback_observe` | `{"session":"S"}` | 重新获取界面和新引用。每页最多 80 项，用 `offset` 传入返回的 `next_offset` 可翻页 |
| `winback_observe` | `{"session":"S","ref":"新引用"}` | 读取单个具有 `read` 能力的文本控件，核对 `observation.text` |
| `winback_close` | `{"session":"S"}` | 完成后关闭。会丢弃未保存内容，先确认工作已保存到需要的位置 |

可以多次循环观察、计划、执行。每次计划只对应一个动作。服务最多保留一张 60 秒有效的票据。`winback_cancel` 可使待执行票据失效。已提交的动作不能撤回，旧控件引用会失效。普通点击和视觉操作只确认提交，需重新观察结果。遇到 `maybe_submitted:true` 时禁止自动重试。

## 自动选择执行方式

- `set` 支持单行和多行文本，`toggle` 用于可切换控件，`select` 用于选项和页签。可用精确、唯一的 `target` 名称代替 `ref`。同名或无名控件需先检查界面，再使用独立引用。
- `click` 优先使用 AT-SPI。单选按钮和页签可转换为控件的选择操作，开关可转换为切换操作。计划中的 `action` 会显示具体动作。已有控件但没有原生动作时，仅对位置明确的有限控件类型考虑控件边界加私有 XTEST。
- 未找到匹配控件且获准视觉输入时，服务可在稳定画面中查找唯一英文单词。两种 OCR 版面识别合并同一位置的候选，保留较低置信度，门槛为 75。禁用、同名、残缺、已失去绑定或动作失败时停止。
- 视觉授权下用 `winback_observe({"session":"S","visual":true})` 获取 PNG、窗口尺寸和 OCR 结果。仅当窗口没有可用的无障碍桥且画面稳定时，才返回 `frame`。此时可以规划 `{"session":"S","op":"point","frame":"F","start":[x,y]}`。拖动改用 `drag` 并增加 `finish`。坐标来自本次窗口图像，单位为像素。画面改变后旧帧失效。
- 执行前会重新扫描目标并比较方法、窗口和控制对象，涉及指针时还要核对当前画面、位置和私有焦点。没有给 AI 的强制选路、前台回退和任意快捷键开关。

## 适用范围

每个 MCP 进程默认最多保持 4 个交互会话，可通过 `--max-sessions` 设为 1 至 6。已有会话时再开应用需传 `alongside:true`。连续空闲 300 秒、关闭会话或断开客户端会终止对应私有实例并清理临时 HOME。需要保留文件时先完成[受限导出](TASKS.md)。

服务不会接管主桌面已打开的程序或复用登录状态。目标需要能在 X11 下独立启动，窗口归属必须可核验。单实例转发、跨进程弹窗、持续动画和不完整的控件树均可能使操作停止。通用控件树上限为 4,096 个节点。发现密码控件时拒绝整窗，缺少无障碍桥时无法识别所有敏感内容。

Xvfb 只隔离显示和输入。程序仍以当前系统用户的权限运行，可以访问该用户的文件和网络，可能与其他实例通信，也可能占用计算资源。请先使用临时数据。本功能只在 Linux 实测。Windows 的授权窗口流程见 [Windows 说明](windows/README.md)。
