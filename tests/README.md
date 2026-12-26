# WinBack MCP 预设任务前台输入联测

仓库 Skill 与 Codex CLI 的现场记录包括 [Windows 同桌面测试](WINDOWS-AGENT.md) 和 [Linux 三次跨软件任务](CODEX.md)。

五款新软件的通用会话联测见[独立报告](GENERAL.md)。模型实时规划的多窗口、弹窗和跨软件任务见[四轮 AI 联测](TASKS.md)。各组结果分别统计。

在 Debian 13 上，用官方 Python MCP SDK 的 `ClientSession` 通过 stdio 启动仓库里的 `winback_mcp.py`。客户端、服务和前台 Mousepad 共享一个专门用于测试的 Xvfb 显示会话。服务为每次探测和执行另开独立的 Xvfb 与 D-Bus 会话。这样即使程序错误地使用继承的显示地址，测试也会在模拟前台发现干扰，不必向真实用户桌面发送按键。

## 两轮结果

| 前台情景 | 采样时长 | 全部输入 | MCP 运行期间输入 | 计划内鼠标移动 | 丢字或错字 | 失焦或活动窗口变化 | 意外移动 | 剪贴板粘贴 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| [鼠标移动](evidence/moving) | 60.145 秒 | 1,196 | 1,189 | 91 | 0 | 0 | 0 | 一致 |
| [鼠标静止](evidence/stationary) | 65.855 秒 | 1,326 | 1,318 | 0 | 0 | 0 | 0 | 一致 |

前台持续向真实 Mousepad 发送模拟按键，每 26 个字符一行，含换行。移动轮每 13 个字符改变一次鼠标位置。记录每次输入的时间、焦点和指针位置，并监控焦点、活动窗口与移动事件。测试开始前复制标记，结束后粘贴、保存，逐字节核对文本。两轮共 2,522 个字符，其中 2,507 个处于 MCP 客户端进程运行时段，其余用于覆盖启动和结束边界。每个后台任务执行期间都有前台按键，28 个操作步骤的完成时间均位于相邻两次前台按键之间。

| 真实应用 | 每轮步骤 | 本机探测选择的方式 | 结果核验 |
| --- | ---: | --- | --- |
| Mousepad | 2 | AT-SPI 控件 | 输入中英文并保存，[文件](evidence/moving/jobs/mousepad/document.txt)字节一致 |
| MATE Calculator | 6 | AT-SPI 控件 | 逐步读数，37 × 19 = 703，[截图](evidence/moving/jobs/mate-calc/calculator.png)经 OCR 复核 |
| Thunar | 3 | OCR 定位后在私有会话使用 XTEST | 进入 ORDERS，新目录 `mcp-7319` 存在，[截图](evidence/moving/jobs/thunar/thunar-after.png) |
| Inkscape | 3 | 在私有会话的预设画布使用 XTEST | [SVG](evidence/moving/jobs/inkscape/drawing.svg) 中恰有一个宽高均大于 25 的矩形 |

每轮另对 Xfce 的“关于”窗口进行只读探测，未执行操作。每轮 11 项拒绝检查全部通过，覆盖打开前台回退、未授权程序、指定显示、路径越界、未签发的票据、不可用的保存按钮、四张已使用的票据及一张已取消的票据。详见[移动轮调用记录](evidence/moving/jobs/client.json)和[静止轮调用记录](evidence/stationary/jobs/client.json)。

**结论范围**　两次测试未观察到上述输入干扰。按键发送间隔的中位数分别为 45.94 和 44.87 毫秒，最大值为 189.74 和 326.97 毫秒。间隔包含测试脚本、调度和检查耗时，不能用来判断实体键盘的延迟。测试没有排除 CPU、内存、磁盘竞争、短暂的剪贴板改写或第三方软件自行唤起其他实例的可能。此处未覆盖 Windows 真机、用户日常桌面或任意软件。另见 [Windows Server 2022 上的 Chrome、微信和 Office 实测](WINDOWS.md)。

## 离线复核

在仓库根目录运行，只需 Python 3。脚本核对输入序列、文本、时间关系、显示身份、操作记录、拒绝清单及保存的文件。导出目录只保留实验数据和截图。实际目录创建、OCR 确认和工作进程报告还会在原始运行目录验证。

```bash
python3 tests/verify_live.py tests/evidence/moving
python3 tests/verify_live.py tests/evidence/stationary
```

## 在 Linux 重新执行

先按 [Linux 依赖说明](../linux/README.md) 和 [MCP 安装说明](../MCP.md) 准备应用与仓库根目录的 `.venv`。以普通用户执行下列命令。未安装 Xfce 的“关于”程序时，可去掉 `--extra /usr/bin/xfce4-about`。复现静止轮时，去掉 `--moving` 并再次创建全新的目录。

```bash
run=$(mktemp -d)
mkdir "$run/front"
/usr/bin/python3 -B linux/mcp_sentinel.py --out "$run/front" --moving -- \
  "$PWD/.venv/bin/python" -B tests/mcp_live.py --out "$run/jobs" --extra /usr/bin/xfce4-about
python3 tests/verify_live.py "$run"
```

监测脚本只应运行可信的本地测试命令。原始目录包含诊断日志和截图。验证器按上述四个实测路径检查，软件版本或布局变化导致路径改变时会报告差异。

## 回归检查

```bash
.venv/bin/python -B -m unittest discover -s tests
/usr/bin/python3 -B -m unittest discover -s linux
bash windows/test-linux.sh
```

初版联测通过 18 项 MCP 适配与票据测试、16 项 Linux 测试、153 项 Windows 模拟逻辑检查和 8 项 OCR 检查。Windows 脚本另需 [.NET 与 OCR 工具链](../windows/README.md)。最新结果见[多平台回归](P0.md)。
