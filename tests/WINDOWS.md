# Windows 同桌面后台操作实测

测试使用 GitHub 提供的临时 Windows Server 2022 Datacenter 虚拟机。每轮的应用和前台编辑器共享一个活动控制台会话。WinBack 在主桌面执行，未启用独立子会话。程序由 `windows\Start.cmd --build-only` 从本仓库源码编译。

**微信 4.2 新增实测**　[微信 4.2.2.13 后台点击](WEIXIN.md)单独验证了打开网络代理设置和返回扫码页，还检查了前台点击是否送达、用户按住鼠标或主动切回时能否停止。下表保留此前六轮测试的原始结果，未将后续点击计入。

## 2026 年 12 月 26 日的基线结果

**6 轮、18 个案例均达到各自的验收条件。** 14 个案例共提交 28 次操作并核对界面效果。另外 4 个案例验证两代微信登录页的读取能力，不计为点击成功。测试只支持下表中的操作范围。

| 软件组及原始记录 | 前台模式 | 案例 | 后台操作 | 任务期间打字 | 任务期间切窗 | 全程收到 / 预期字符 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [Chrome、记事本、WPF](evidence/windows/core-fixed.json) | 持续打字 | 4 | 11 | 701 | 0 | 833 / 833 |
| [Chrome、记事本、WPF](evidence/windows/core-switching.json) | 切窗、移鼠和粘贴 | 4 | 11 | 809 | 46 | 1,336 / 1,336 |
| [微信 4.2 和 Office](evidence/windows/apps-fixed.json) | 持续打字 | 4 | 3 | 1,496 | 0 | 1,634 / 1,634 |
| [微信 4.2 和 Office](evidence/windows/apps-switching.json) | 切窗、移鼠和粘贴 | 4 | 3 | 809 | 48 | 1,360 / 1,360 |
| [经典微信 3.9](evidence/windows/classic-fixed.json) | 持续打字 | 1 | 0 | 60 | 0 | 93 / 93 |
| [经典微信 3.9](evidence/windows/classic-switching.json) | 切窗、移鼠和粘贴 | 1 | 0 | 70 | 4 | 143 / 143 |
| **合计** | | **18** | **28** | **3,945** | **98** | **5,399 / 5,399** |

后台任务运行期间累计监测约 190 秒，采样 12,304 次。计入前后对照时段后，共采样 14,346 次，前台打字 4,543 个字符，另有 107 次计划内粘贴和切窗。逐个编辑框核对全文相同。没有检测到目标进入前台、意外失焦、指针偏移、剪贴板变更或输入错误。采样最长间隔 28 毫秒，模拟输入最长间隔 109 毫秒。间隔包含系统调度及预定操作耗时，不能用来估算人手打字延迟。

六轮都使用[同一版程序和测试代码](https://github.com/nanzhou02/WinBack/tree/226c6d8b2c4ea20be4b9449e25085520c1246948)。仓库保留了成功记录和下方的失败对照，便于核对前台监测是否有效。

### 如果用户在提交前切回目标窗口

另一次[独立对照](https://github.com/nanzhou02/WinBack/actions/runs/51986104156)覆盖 Chrome 普通窗口、Chrome 应用窗口、经典记事本和 WPF。测试宿主在取得写入计划后停止模拟打字，主动把目标窗口交给用户。四次都检测到目标在前台。MCP 拒绝执行，重复使用同一凭据也被拒绝。随后用未分发到原生程序的原始计划独立验证 C# 端，它也在提交前拒绝了操作。四个输入框回读均与原文一致。

[对照数据](evidence/windows/takeover.json)中，每个案例都记录到一次预期失焦，`clean=false` 表示监测器确实发现了主动切换。该组单独统计。与常规测试相比，[对照代码](https://github.com/nanzhou02/WinBack/commit/46636b447a07a6f9d61b2602875a46b9460e7027)仅更改测试宿主和测试客户端。主分支的测试不会在任务途中主动切换到目标窗口。用户在操作已经发出后切回窗口，仍可能看到操作已生效。

## 实际操作

| 应用 | 验收依据 |
| --- | --- |
| Chrome 159.0.8154.59，普通窗口和 `--app` 窗口 | 在[本地测试页](windows_lab/winback.html)填入 `WB-17-中文` 并读回，点击后核对响应文字，再勾选复选框、切换单选项并逐项核对状态。每个窗口使用独立临时配置，没有开启远程调试、强制无障碍参数或同步 |
| 经典记事本 10.0.20348.1 | 将样本文本替换为含中文的两行内容，逐字读回。未覆盖 Windows 11 的新版记事本 |
| 仓库自带的 WPF Demo | 输入 `WB-001` 并查询，重新扫描确认“已找到 WB-001” |
| Microsoft 365 Word、Excel、PowerPoint 16.0.20326.20498 | 只在查看器模式打开[生成的样本](windows_lab/fixtures.py)。逐一确认文档身份、查看器提示和 `View` 选项卡从未选中变为选中，并比较源文件操作前后的 SHA-256 |
| 微信 4.2.2.13 与经典微信 3.9.12.57 | 只读识别“仅传输文件”、网络代理设置或设置、关闭。额外验证经典微信登录窗口拒发写入凭据。见下文 |

Office 另有[独立的测试端核对](windows_lab/OfficeFixture.cs)。它使用 Office 对象模型核实测试文件路径，在 Word 正文、Excel 的 A1 和 PowerPoint 首张幻灯片标题查找 `WB-Office-17`。该代码只在测试宿主中使用。WinBack 自身通过 UIA 读取 Word 正文，通过 Windows OCR 识别 PowerPoint 标题。Excel 单元格内容由测试宿主核实。这里验证了 WinBack 切换三个应用选项卡的能力，未验证通用表格读取或 Office 编辑。

## 复现的问题和修复

[修复前的失焦记录](evidence/windows/focus-loss.json)保留了诊断任务的提交号和原始计数。早期任务仅收集数据，即使 Actions 显示绿色，单项仍可能失败。

- 同一应用的写入和点击分别测试。关闭 UIA 客户端自动聚焦后，[写入](https://github.com/nanzhou02/WinBack/actions/runs/51979394624)仍有 98 次采样发现 Chrome 在前台，WPF 为 198 次。[点击](https://github.com/nanzhou02/WinBack/actions/runs/51979887738)分别为 82 和 68 次。这四个案例中，前台输入框各失焦一次。检测后中止不能消除已经发生的打断。
- 主桌面通过 UI Automation 发现控件，用单独的 CUIAutomation8 客户端关闭自动聚焦，在授权进程和窗口内复核完整运行时标识、属性、语义和状态。提交使用 `LegacyIAccessible.SetValue`、`DoDefaultAction` 或不含取焦标志的 `Select`。无法绑定时不退回普通 Invoke、键鼠或坐标。详见 [NoFocus.cs](../windows/NoFocus.cs)。
- 经典记事本的多行正文只有可读 TextPattern。新增[受限编辑通道](../windows/NativeEdit.cs)，校验标准 Unicode Edit 控件及原文，在选中和替换之间再次检查授权、前台、文本、长度限制和选区。成功后从原控件回读。中止时可能已改变后台选区。
- [计划与提交](../windows/Router.cs)绑定了执行接口。会话写入在提交前重新比较计划绑定的原文。Python 端拒绝缺少新版执行接口信息的主桌面写入计划。更新后请关闭旧面板并重新运行 `windows\Start.cmd`。
- 经典微信 3.9.12.57 的登录窗口有一层[实测的装饰阴影](https://github.com/nanzhou02/WinBack/actions/runs/51984146540)。此前程序将它当作非模态附属窗口，导致扫描停止。[窗口归属检查](../windows/Common.cs)现在只排除同进程直接拥有、空标题、无子控件、已禁用且不能激活的 `popupshadow`。窗口样式和扩展样式必须分别严格等于 `0x9C000000` 和 `0x080800A0`。未知窗口继续阻止操作。

## 如何理解微信结果

**微信 4.2.2.13**　在不同的临时机上分别调用登录页上的“仅传输文件”“网络代理设置”“关闭”。[三次辅助功能调用](evidence/windows/weixin-clicks.json)都返回了，前台检查未见异常，但登录页没有可核实的改变。[直接调用 MSAA](https://github.com/nanzhou02/WinBack/actions/runs/51983398458)也没有打开可确认的设置窗口。[单独测试普通 Invoke](https://github.com/nanzhou02/WinBack/actions/runs/51982897818)时，微信实际抢到前台一次，149 次采样记录到微信位于前台。此诊断代码未进入主分支。基线测试只给了读取权限。后续的[受限点击路径](../windows/Weixin.cs)直接核对同一窗口内的页面变化，见[专项测试](WEIXIN.md)。

**经典微信 3.9.12.57**　[点击“仅传输文件”](https://github.com/nanzhou02/WinBack/actions/runs/51984580207)时，即使用 `LegacyIAccessible.DoDefaultAction`，前台仍失焦一次，68 次采样检测到微信在前台。现已将主桌面的 `WeChat.exe` 和 `WeChatLoginWndForPC` 这一组合限制为只读。测试宿主故意模拟旧面板给出写权限。要求探测结果中的 `canAct` 为假，原生命令和 MCP 均不签发点击凭据。

两版均使用腾讯签名的程序。客户端通过 `winback_goal` 和 `winback_advance` 核对登录页的三个可用按钮，要求三项条件全部满足、零提交。按钮存在不证明可在后台点击。测试机没有微信账号，没有登录、扫码、查看聊天记录、发送消息或文件，也没有采集微信截图。登录后的聊天窗口不在验证范围内。

## 测量方法

1. [测试宿主](windows_lab/Programs.cs)只启动固定程序和临时样例，核对路径、进程、启动时间和窗口。程序启动、首次隐私提示、打开文档、建立前台和预置剪贴板在测量前完成。测试仅覆盖已经打开、未最小化、用户切走的目标。
2. [前台程序](windows_lab/Foreground.cs)模拟持续打字。切换组每输入 18 个字母，在自己的编辑框粘贴 `WB-paste`、移动指针并切换到另一个编辑窗口。两个窗口来自同一个测试进程。测试宿主的模拟输入只在一次性测试机运行，不编入 WinBack 客户端。
3. [测试客户端](windows_lab/exercise.py)调用与 MCP 工具相同的 Python `Service.call`。它从本轮实际 UIA 结果定位控件，调用计划和单次执行接口，再重新观察结果。这一轮使用可复现的测试指令，未让模型自主规划，也没有调用浏览器调试协议。
4. 采样线程检查前台 HWND、指针和剪贴板序列号。另用前台事件通知、两个文本框的失焦事件和逐字符比较检查输入。测量中不抢回前台。`task_*` 从宿主发出就绪信号到收到客户端结束信号，另有开头基线和结束后的监测。`key_events` 按输入字符计数，每个字符包含一次按下及释放。`sent` 还包含粘贴字符。
5. 程序主动弹窗、输入法与快捷键、共享文件、系统资源竞争、采样间隔内的极短变化都可能产生影响。这些数据不能保证其他版本、Windows 10/11 或个人桌面始终零干扰。

## 复核和重跑

从仓库根目录运行 `python -B tests/verify_windows.py`，仅需 Python 标准库。`baseline` 检查六轮基线记录的固定摘要、应用清单、动作顺序、接口、效果、前台计数和四个独立切回案例。`weixin42` 检查后续两轮微信点击和用户接管。`core_regression` 检查与微信复测同版的 Chrome、经典记事本和 WPF。`--source` 将当前 Windows 源码、Python 桥接层、测试程序及工作流的摘要与后续三轮实测记录比较。当前 0.6 已更改桥接层和 Windows 代码，不能用历史记录证明当前源码的真机结果。需要比较时请在历史版本 [df96e67](https://github.com/nanzhou02/WinBack/tree/df96e67) 运行带 `--source` 的检查。摘要统一换行符，以便比较 GitHub Windows 签出和 Linux 签出。离线检查不访问电脑桌面，验证的是记录的内部一致性。原始任务链接可在记录的 `job.html_url` 中查到。

在 GitHub Actions 中手动启动 [Windows desktop lab](../.github/workflows/windows-desktop-lab.yml)。该工作流只响应 `workflow_dispatch`，没有定时或推送触发器。它在 GitHub 托管的临时 Windows 2022 桌面上运行，使用只读仓库权限。测试宿主会生成输入，切勿在个人电脑上运行宿主。

| 选项 | 含义 |
| --- | --- |
| `suite=core`，默认 | 两种 Chrome 窗口、经典记事本、WPF，前台固定在一个编辑窗口 |
| `switching` | 在所选组中启用双窗口切换、移鼠和粘贴 |
| `suite=classic` | 检查经典微信登录页的只读保护，另起一台临时机，避免两代客户端互相影响 |
| `suite=weixin` | 检查新版微信登录页的三个按钮。两版均校验安装包的固定 SHA-256 和腾讯签名，并核对程序签名 |
| `suite=weixin-click` | 打开代理设置、返回并独立验收页面，追加鼠标按住和用户切回对照。此组不启动 Office |
| `suite=weixin` 和 `viewer` | 另在本轮临时机接受 Microsoft 365 Apps 许可，仅启用查看器模式。未经许可请保持 `viewer` 关闭 |

Office 通过微软签名的部署工具安装。测试设置 `ViewerMode=1`、`AUTOACTIVATE=0`，拒绝可选诊断数据，不登录、不购买、不激活。只有在查看器提示和测试文档标题都匹配时才允许切换选项卡。文档由测试程序现场生成。菜单命令、宏、编辑、保存和付费功能不在测试范围。上游安装文件变更时，校验会失败，更新前必须核实公开清单与签名。

本地回归另含 312 项 C# 模拟检查、48 项 User32 窗口与编辑检查、8 项文字定位检查和 MCP 到 C# 的跨进程测试。见 [windows/test-linux.sh](../windows/test-linux.sh)。这些检查与真实 Windows 桌面数据分开统计。
