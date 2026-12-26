# WinBack

让 AI 在后台操作桌面软件，同时保留用户的前台输入。Windows 和 Linux 使用同一个本机 MCP 服务。支持窗口控件操作和独立显示会话，无需虚拟机。

| 我想做什么 | 入口 | 目前的验证范围 |
| --- | --- | --- |
| 让 AI 连续操作新软件 | [Linux 通用会话](INTERACTIVE.md) · [五款软件联测](tests/GENERAL.md) | 实时探测控件，自动选择 AT-SPI、控件位置或 OCR，支持私有画面点击和拖动 |
| 让 AI 调用 WinBack | [MCP 安装、配置与工具说明](MCP.md) · [端到端联测](tests/README.md) | 官方 SDK 客户端与本机 stdio 服务在 Linux 实测，Codex CLI 在临时配置中验证注册 |
| 授权并操作 Windows 桌面窗口 | [Windows 使用说明](windows/README.md) · [本机 AI 接入](windows/LOCAL_AI.md) | C# 交叉编译、153 项模拟逻辑检查和 8 项 OCR 匹配检查。需继续验证 Windows 真机 |
| 在 Linux 上自动编辑、计算、管理文件、绘图 | [Linux 使用说明](linux/README.md) · [JSON 示例](linux/examples) | 已在 Debian 13 和 4 个真实应用中执行预设任务 |
| 查看后台操作期间的前台输入 | [实测记录](linux/evidence) · [离线报告](linux/report.html) | 3 轮并发和 2 轮空闲对照。下载仓库后在浏览器打开 HTML 即可 |
| 对比已有方案 | [同类项目和适用范围](RELATED.md) | 包括已打开的窗口、隔离桌面和已登录的 Chrome |

## 后台操作流程

1. **探测**　Linux 用 `winback_open` 打开本机授权的应用，之后用 `winback_observe` 反复查看同一窗口。旧任务和只读诊断可用 `winback_probe`。Windows 只检查面板授权的目标。
2. **计划**　`winback_plan` 选择可用方法并返回 60 秒一次性票据。不能定位、条件不满足或能力不足时停止。
3. **执行与核验**　`winback_execute` 提交前复核目标。通用会话可回读文本、开关和选中状态，点击后需重新观察实际效果。`winback_cancel` 可取消未执行的计划。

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
