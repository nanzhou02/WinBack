# WinBack

在前台继续打字，让自动化程序在后台操作桌面软件。WinBack 是一组 Windows 与 Linux 原型，探索两条路径：直接调用目标应用的无障碍控件，或在另一个显示会话中运行需要真实键鼠事件的应用。两套实现均无需虚拟机。

| 我想做什么 | 入口 | 目前的验证范围 |
| --- | --- | --- |
| 授权并操作 Windows 桌面窗口 | [Windows 使用说明](windows/README.md) · [本机 AI 接入](windows/LOCAL_AI.md) | C# 交叉编译、91 项模拟逻辑检查和 8 项 OCR 匹配检查。需继续验证 Windows 真机 |
| 在 Linux 上自动编辑、计算、管理文件、绘图 | [Linux 使用说明](linux/README.md) · [JSON 示例](linux/examples) | 已在 Debian 13 和 4 个真实应用中执行预设任务 |
| 查看后台操作期间的前台输入 | [实测记录](linux/evidence) · [离线报告](linux/report.html) | 3 轮并发和 2 轮空闲对照。下载仓库后在浏览器打开 HTML 即可 |
| 对比已有方案 | [同类项目和适用范围](RELATED.md) | 包括已打开的窗口、隔离桌面和已登录的 Chrome |

## Linux 实测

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

- Linux 提供四种明确限定的 JSON 任务。目标程序在新建的私有 Xvfb 会话中启动，不能接管主桌面现有窗口。绘图采用预先指定的工具和相对位置。
- Windows 对主窗口、截图和子会话操作分别设置条件。控件提供程序仍可能激活窗口或弹出对话框。子会话与原会话的应用状态可能不同。
- 独立显示只隔离界面和输入。文件、网络以及 CPU 等资源仍由当前系统用户共享。请先用测试文档，不要将敏感截图、日志或账号资料提交到仓库。
- 本仓库不含模型、账号密钥或远程控制服务。调用端需要在目标机器上运行，并遵守各平台的授权与停止条件。
