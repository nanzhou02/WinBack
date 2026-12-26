# WinBack Linux ｜ 后台操作适配层

这个试用版在 Linux 上打开已安装软件的新实例，能让本地 AI 客户端通过受限的 JSON 任务调用。无需虚拟机或模型密钥。Windows 版保持独立，本包无法从网页连接你的 Windows 桌面或接管已有登录窗口。

## 通用会话

需要让模型协调多个应用、在同一进程里切换窗口，或处理经过明确授权的弹窗时，请看[跨软件任务与权限](../TASKS.md)和[真实应用联测](../tests/TASKS.md)。每个应用实例使用独立的显示服务、临时目录和会话总线。

在 MCP 服务启动时用 `--allow-app` 登记可执行文件，AI 可通过 `winback_open` 打开任意已登记的程序，用 `winback_observe` 查找本次窗口的控件，在同一实例中多次规划、执行、读取和核验。无需把程序加入内置任务表。参见[配置与操作示例](../INTERACTIVE.md)及[前台联测](../tests/GENERAL.md)。下文的四个命令行任务和一次性探测仍独立可用。

## 一次性探测与严格后台模式

[统一 MCP 服务](../MCP.md) 和本地命令行共用适配器。下列命令会在新建的显示环境中打开一次性样例，读取实时控件、窗口图像与 OCR 能力，不向目标发送输入。

```bash
/usr/bin/python3 winback-linux probe mousepad --out check-editor
/usr/bin/python3 winback-linux probe mate-calc --label multiply --out check-calc
/usr/bin/python3 winback-linux probe thunar --label ORDERS --out check-files
/usr/bin/python3 winback-linux probe inkscape --out check-draw
```

报告的 `atspi.status` 为 `partial` 时，最多只采集前 400 个节点的诊断信息，不能据此断言按钮不存在。`recommendation.route` 可能为 AT-SPI、OCR + XTEST、XTEST 或 STOP。画布动作仅支持预设测试布局。探测和执行使用不同的新实例，任务本身会重新检查。输入前校验 Xvfb 进程启动时间、锁文件、私有认证、显示与总线绑定、进程和窗口。任何失败都不会转向用户原来的显示会话。

## 先看实验

打开 `report.html` 就能离线查看三轮并发测试、时间线和原始窗口截图。每轮的完整记录在 `evidence/`。可以在没有桌面、没有安装图形软件的情况下用 Python 3 独立核对保存内容、操作与按键的先后关系和鼠标采样。

```bash
python3 check_results.py evidence/still evidence/moving evidence/repeat
```

## 在 Debian 13 上复现

使用普通用户和发行版的 Python 3.13。以下命令安装测试应用、无障碍接口、窗口管理器、英文 OCR 和虚拟显示服务。若这些依赖已就绪，跳过安装。更改系统软件包需要本机管理权限，运行适配层无需管理员。

```bash
sudo apt install python3-gi python3-xlib python3-pil gir1.2-atspi-2.0 at-spi2-core \
  xvfb xauth xfwm4 dbus-daemon dconf-service dconf-gsettings-backend libglib2.0-bin \
  gsettings-desktop-schemas libatk-bridge2.0-0t64 tesseract-ocr tesseract-ocr-eng \
  mousepad mate-calc thunar inkscape fonts-dejavu-core

/usr/bin/python3 winback-linux test --out results-1
/usr/bin/python3 winback-linux test --moving --out results-2
/usr/bin/python3 check_results.py results-1 results-2
```

每次指定一个还不存在的输出目录。命令退出码为 0 表示核验通过。执行中可用 Ctrl+C 停止，已经写入的文件会保留。失败时查看目录内的 `report.json` 和 `*.log`，核对当前状态后再决定是否重做。不要自动重放一次状态不明的点击。图形程序会在每次任务结束时关闭。

## 给本机 AI 的命令

本机客户端可以把一份 JSON 传入标准输入，或指定一个文件。每次只运行一个已实现的任务。终端输出给出 `ok` 和机器可读报告路径。输出目录由调用方指定。参数中不接受任意程序、shell 指令、任意快捷键或已有的窗口 ID。

```bash
echo '{"op":"multiply","a":37,"b":19}' | /usr/bin/python3 winback-linux run - --out calc-1
/usr/bin/python3 winback-linux run examples/write.json --out edit-1
/usr/bin/python3 winback-linux run examples/folder.json --out files-1
/usr/bin/python3 winback-linux run examples/rectangle.json --out drawing-1
```

| 任务 | 参数 | 实际操作及检查 |
|---|---|---|
| write | text 为 1 至 20000 个字符，换行用 LF | 对新建空文件的 Mousepad 编辑区写入，按保存按钮，核对 UTF-8 文件。必要时会补末尾换行 |
| multiply | a、b 各为 1 至 99 的整数 | 逐个按 MATE Calculator 按钮，逐步读回。核对乘积，并在报告中单列截图 OCR 是否也命中 |
| folder | name 以小写英文字母开头，后续可含小写字母、数字和短横线，最多 36 个字符 | 在输出目录预置空的 Project/ORDERS，识别并进入 ORDERS，使用 Thunar 的新建对话框创建指定子目录 |
| rectangle | end 为画布窗口的相对终点 [x,y]，x 在 0.46 至 0.64，y 在 0.50 至 0.69 | 打开空白 SVG，在 Inkscape 用矩形工具从窗口相对位置 [0.38,0.42] 拖到终点，保存后解析 SVG |

建议先用非敏感样例。报告和截图会保留在输出目录，生成的文本和路径也可能出现在其中。程序没有常驻服务和远程访问端口。下载包只含代码、示例和实测结果，应用与系统依赖需另装。

## 自动选择操作方式

1. **语义控件**　`winback/access.py` 用 AT-SPI 查找当前进程的按钮和多行编辑区。核对 PID、进程启动时间、控件归属、有效性和唯一性。该路径可以操作被遮挡的窗口，不用移动鼠标、切换焦点或写剪贴板。
2. **视觉定位**　`Target.invoke` 先查同名按钮。找不到这类按钮，且任务明确允许视觉点击时，才对目标窗口调用 Tesseract。仅接受唯一的英文单词和至少 75 的识别分数，点击前比对两帧。禁用、同名歧义、操作失败时会停止。
3. **独立显示会话**　点击、快捷键和绘图拖动只对临时 Xvfb 内的目标发出。程序检查显示服务、认证文件、窗口 PID、焦点和指针落点。画布位置由适配代码指定，未使用通用视觉模型规划任意软件。单独任务同样从私有显示会话启动，避免新程序出现在用户桌面。

扩展软件时，在 `winback/jobs.py` 增加受控任务，通过 `desktop.launch` 绑定进程，按需使用 `Target.text`、`Target.invoke` 或显式授权的 `Target.draw`。同时在 `runner.validate` 和 `worker.execute` 登记参数及操作。每个动作需要与应用相关的结果核验。不要把不可信命令直接传进 Python API。

## 测试能说明什么

- 每轮由两个 Xvfb 显示服务、各自的 D-Bus 和临时用户配置组成，不继承外部 DISPLAY、WAYLAND_DISPLAY、会话总线或 XAUTHORITY。Xvfb 只提供独立显示与输入，应用仍使用同一 Linux 用户的文件权限和计算资源，无法用作恶意程序的安全沙箱。
- 测试桌面 A 的前台和后台是两个真实 Mousepad 进程。先布局再开始计量，启动和退出阶段不算在并发输入时间内。前台窗口完全覆盖后台编辑区，计算器在旁边且没有焦点。检查前后窗口层叠顺序和位置。前台用 XTEST 模拟用户，复制标记、连续键入编号行、粘贴、保存并逐字节核对。移动模式每 13 个字符移动一次指针。
- 独立的 X11 客户端检查每个键的输入焦点、指针位置和剪贴板所有者，并监听焦点丢失、活动窗口变化及指定窗口收到的移动事件。它只记录自己发出的测试字符。短暂的未采样事件可能漏检。剪贴板内容由结尾的实际粘贴核验。
- 桌面 B 在上述输入期间操作 Thunar、Inkscape。报告使用同一台机器上的单调时钟。每项任务均需与输入有交集，全部 14 个动作记录的前后均需有按键。操作时间戳记录的是适配层完成该步骤的时间。按键发送间隔包含调度、检查与模拟输入开销，无法据此推算物理键盘延迟。
- 结果适用于这四款应用、英文界面、1280×900 X11 环境及指定动作。尚未验证用户的真实 Windows 桌面、原生 Wayland 窗口、锁屏、单实例软件或不同系统负载下的响应速度。共享桌面和本地输入设备均未被接入。真实应用可能自己打开对话框、争抢焦点或占用 CPU。

## 核对对照组和报告

```bash
/usr/bin/python3 control.py --out idle-new
python3 make_report.py
```

对照组打开相同的三个窗口，后台保持空闲，前台使用同一套检查与复制、输入、粘贴流程。随包的 `make_report.py` 会读取内置的 `evidence/still`、`moving`、`repeat` 和 `idle`、`idle2`，重新生成随包的 HTML。单独新跑的目录请用其中的 `report.json` 查看。开发阶段遇到过启动焦点超时，已将窗口管理器就绪检测与启动焦点检查分开，纯控件目标无需先获得焦点。报告注明了修复后的样本范围。

已安装依赖时可在本目录运行 `/usr/bin/python3 -B -m unittest discover -v`。检查覆盖默认桌面拒绝、环境隔离、未知参数、越界拖动、部分输入、OCR 歧义、动态控件、旧引用、计划变更和控件操作失败后禁止重复点击。MCP 预设任务的前台输入联测见[复现步骤](../tests/README.md)。
