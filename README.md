# WinBack

**Codex 快速开始**　用本机 Codex 打开项目根目录，输入 `$winback 只检查当前可用的后台能力，不打开应用`。Windows 首次使用可双击 `windows\Connect-Codex.cmd`。在本机面板选择目标并授权后，一句话即可交代任务。见[首次使用](WinBack-Codex.md)、[项目 Skill](.agents/skills/winback/SKILL.md)和[接入、字段授权与敏感动作确认](AGENT.md)。

**MCP 0.6**　`winback_status` 增加只读自检。`winback_plan` 可声明预期效果，执行后只读等待，已经满足时跳过提交。本机策略可限制允许查看及修改的字段。敏感动作默认停止，单步操作可由用户在独立终端逐次确认。见 [Windows 上的 Codex 实测](tests/WINDOWS-AGENT.md) 和 [Linux 跨应用实测](tests/CODEX.md)。

**[Codex 在 Windows 同桌面实测](tests/WINDOWS-AGENT.md)**　Chrome、微信登录页、Office 查看器和 WPF 共 6 个案例通过。8 次后台执行均通过回读，前台收到的 7,772 个字符和 1,079 次点击与预期一致。监测限于临时 Windows Server 2022 的指定操作。

让 AI 在后台操作桌面软件，同时保留用户的前台输入。Windows 和 Linux 使用同一个本机 MCP 服务。支持窗口控件操作和独立显示会话，无需虚拟机。

**跨软件任务**　两端都支持多会话、多窗口、受限弹窗、逐步规划、等待和验收条件。可在开始时指定必须读到的数字、文档内容或 CSV 状态。没有验收依据的写入会标为 `needs_review`。先看 [Windows 面板配置](windows/TASKS.md)、[Linux 会话配置](INTERACTIVE.md)和[本轮测试结果](tests/P0.md)。

**[微信 4.2.2.13 后台点击](tests/WEIXIN.md)**　支持在未登录的扫码页打开“网络代理设置”和“返回”。两轮 Windows 同桌面测试验证了 12 次页面切换。前台两个编辑器共收到 1,017 / 1,017 个输入和粘贴字符、169 / 169 次鼠标点击，未检测到意外失焦或移鼠。按住鼠标或主动切回微信时，新提交被拒绝。经典版登录窗口仍强制只读。登录后的聊天操作未验证。

[Windows 同桌面基线](tests/WINDOWS.md)在临时 Windows Server 2022 上复现并修复了 Chrome 和 WPF 操作抢焦点的问题。六轮复测中，Chrome、经典记事本、WPF 和 Office 查看器完成 28 个后台动作，前台模拟输入与粘贴的 5,399 个字符全部一致，未检测到意外失焦或移鼠。

**Windows 更新**　关闭旧面板，再运行 `windows\Start.cmd` 重新编译。应用自行弹窗、换版本或使用不同控件都可能改变结果。

在八次 Linux 隔离桌面测试中，MCP 客户端运行期间共记录 10,125 次前台按键，前台两款编辑器还完成 30 次计划切换和中文粘贴。逐字节核对一致，未观察到意外失焦或移鼠。

| 我想做什么 | 入口 | 目前的验证范围 |
| --- | --- | --- |
| 让 AI 在多个应用和窗口间完成任务 | [规划、弹窗和验收](TASKS.md) · [本轮回归](tests/P0.md) · [初版四轮 AI 实测](tests/TASKS.md) | Linux 上完成报价、库存纠错与发货清单、跨窗口编写指南。增加延迟结果、错误数量、只读查询和往返切换回归 |
| 让 AI 连续操作新软件 | [Linux 通用会话](INTERACTIVE.md) · [五款软件联测](tests/GENERAL.md) | 实时探测控件，自动选择 AT-SPI、控件位置或 OCR，支持私有画面点击和拖动 |
| 让 AI 调用 WinBack | [MCP 安装、配置与工具说明](MCP.md) · [端到端联测](tests/README.md) | Codex CLI 已在临时 Windows 与 Linux 环境中验证注册、读取项目 Skill 信息和调用 MCP 工具 |
| 授权并操作 Windows 桌面窗口 | [Windows 使用说明](windows/README.md) · [多应用任务](windows/TASKS.md) · [单窗口命令](windows/LOCAL_AI.md) | [Windows Server 2022 实测及限制](tests/WINDOWS.md)。Windows 10/11、本机输入法与子会话需另行验证 |
| 在 Linux 上自动编辑、计算、管理文件、绘图 | [Linux 使用说明](linux/README.md) · [JSON 示例](linux/examples) | 已在 Debian 13 和 4 个真实应用中执行预设任务 |
| 查看后台操作期间的前台输入 | [实测记录](linux/evidence) · [离线报告](linux/report.html) | 3 轮并发和 2 轮空闲对照。下载仓库后在浏览器打开 HTML 即可 |
| 对比已有方案 | [同类项目和适用范围](RELATED.md) | 包括已打开的窗口、隔离桌面和已登录的 Chrome |

## 后台操作流程

1. **探测**　`winback_open` 在 Linux 新开私有实例，在 Windows 绑定已经由用户授权的面板。用 `winback_windows` 查窗口归属，`winback_observe` 查看当前控件，`winback_probe` 检查能力。
2. **规划**　单步操作用 `winback_plan` 取得一次性票据。多步任务用 `winback_goal` 指定应用、目标和验收条件，由 MCP 客户端的模型根据最新观察选择下一步。支持 MCP Sampling 和客户端逐轮决策。
3. **执行与核验**　`winback_execute` 提交前复核目标。自动任务同样逐步计划、执行、读回，遇到未知弹窗或结果不明时停止。`winback_cancel` 可丢弃单步票据，`winback_stop` 可停止后续规划。

实测用真实应用和独立的前台 Mousepad 模拟持续打字、移动指针及粘贴。可查看[报价单](tests/evidence/agent-quote/jobs/quote.md)、[小额报价单](tests/evidence/agent-quote-small/jobs/quote.md)、[纠正后的库存表](tests/evidence/agent-dispatch/jobs/corrected.csv)、[发货清单](tests/evidence/agent-dispatch/jobs/dispatch.md)和[设置指南](tests/evidence/agent-guide/jobs/guide.md)。数据均为测试样例。

**严格后台模式**没有前台回退开关。它限制 WinBack 自己的行为，无法阻止外部程序自行弹窗或占用计算资源。Linux 和 Windows 的可用动作不同。详细限制见 [MCP 使用边界](MCP.md)。

## Linux 适配层原始基准

[预设任务 MCP 联测](tests/README.md)中，4 款软件各完成两轮任务。MCP 客户端运行期间，另一显示会话中的前台编辑器共收到 2,507 个模拟输入字符。两轮均未检测到丢字、失焦、意外移鼠或剪贴板粘贴内容变化。下面保留初版适配层的独立基准。


每轮在私有 X11 显示会话 A 中运行两个 Mousepad 进程和一个计算器。前台模拟用户复制标记、打字、粘贴和保存。后台编辑区被前台窗口完全覆盖，计算器保持失焦。显示会话 B 同时运行文件管理器和绘图程序。

| 目标 | 执行动作 | 核验方式 |
| --- | --- | --- |
| Mousepad | 通过 AT-SPI 写入中文并保存 | 对照磁盘上的 UTF-8 文件 |
| MATE Calculator | 逐个按下按钮，计算 37 × 19 | 每步读回，最终用 OCR 确认 703 |
| Thunar | 用 OCR 定位 ORDERS，双击后在对话框新建目录 | 核对磁盘目录和窗口截图 |
| Inkscape | 用画布工具拖动绘制矩形，保存 SVG | 解析 SVG 核对图元和尺寸 |

三轮共输入 832 个字符（含换行），保存内容逐字节一致。前台计划移动指针 23 次，未检测到额外移动、失焦或剪贴板内容错误。并发时按键发送间隔最长约 346 毫秒。这是模拟器的发送间隔，包含检查与系统调度时间，无法据此承诺零卡顿。

![隔离桌面中的 Inkscape 已绘制并保存矩形](linux/evidence/moving/inkscape-after.png)

### 先复核已有记录

只需要 Python 3 的标准库。

```bash
cd linux
python3 check_results.py evidence/still evidence/moving evidence/repeat
```

按 [Linux 依赖说明](linux/README.md) 安装应用后，可执行新一轮测试。每次使用新的输出目录。

```bash
/usr/bin/python3 winback-linux test --moving --out results-1
/usr/bin/python3 winback-linux run examples/multiply.json --out calc-1
```

### 在 Windows 试用

进入 `windows`，用普通用户运行 `Start.cmd`，再按照 [演示步骤](windows/README.md) 使用虚构记录测试。先评估目标应用的原生控件是否足够。需要独立键鼠的场景，再评估操作系统是否支持子会话。

可在安装 .NET 8 SDK、GCC 和 Tesseract 英文包的 Linux 主机上，从仓库根目录用 `bash windows/test-linux.sh` 运行 Windows 版逻辑与文字匹配测试。脚本将 Windows 接口替换为测试实现，不会启动 Windows 应用。

## 使用边界

- Linux 可按本机用户的授权操作新软件，另保留四种 JSON 任务。目标程序在新建的私有 Xvfb 会话中启动，不能接管主桌面现有窗口。通用会话在关闭或空闲超时后丢弃，注意先保存工作。
- Windows 对主窗口、截图和子会话操作分别设置条件。控件提供程序仍可能激活窗口或弹出对话框。子会话与原会话的应用状态可能不同。
- 独立显示只隔离界面和输入。文件、网络以及 CPU 等资源仍由当前系统用户共享。请先用测试文档，不要将敏感截图、日志或账号资料提交到仓库。
- 本仓库不含模型、账号密钥或远程控制服务。调用端需要在目标机器上运行，并遵守各平台的授权与停止条件。
