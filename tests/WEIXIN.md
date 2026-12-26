# 微信 4.2.2.13 后台点击实测

**已验证的操作限于打开网络代理设置和返回扫码页。** 2026 年 12 月 26 日，在两台临时 Windows Server 2022 Datacenter 上各完成 3 次往返。12 次操作均核实了目标页面。微信和前台编辑器共享活动控制台，未使用独立子会话。测试没有登录、扫码、读取聊天、发送内容、截图、切换代理或保存设置。

## 怎么用

1. 关闭旧面板，运行 `windows\Start.cmd` 编译并打开面板。选择已打开、未最小化的 `Weixin.exe` 登录窗口。只需勾选“允许填写和点击”，点“授权操作”，再切回其他应用。没有开启这项权限时只能读取。
2. 在 MCP 会话中先 `winback_observe`，选择可用且动作包含 `click` 的按钮，用其 `ref` 调用 `winback_plan`。确认 `route=weixin-button`，`provider=Weixin.WM_LBUTTONDOWN+WM_LBUTTONUP`。目标和权限均正确时，调用一次 `winback_execute`。
3. 打开设置后检查 `verified=true` 和 `page=proxy`。重新观察页面，单独规划“返回”按钮，执行后检查 `verified=true` 和 `page=login`。使用 `winback_goal` 时只给 `targets` 列出这两个现场名称。无需 `visual`、OCR 或图像点击权限。
4. 若使用默认单窗口面板，也可在 `windows` 目录逐步执行以下命令。按 `scan` 的实际语言和标签传参。两张票据均来自对应的 `auto` 输出，各自有效 60 秒。替换占位符后再运行，切勿将界面内容当作脚本。

```powershell
.\bin\WinBack.exe scan
.\bin\WinBack.exe auto click 'Network proxy settings'
.\bin\WinBack.exe run click 'Network proxy settings' 'OPEN_TICKET'
.\bin\WinBack.exe scan
.\bin\WinBack.exe auto click 'Back'
.\bin\WinBack.exe run click 'Back' 'BACK_TICKET'
```

出现不支持的版本、鼠标占用、窗口变化、页面不明或 `maybeSubmitted=true` 时停止并人工核实。不要自动重试，也不要改用全局鼠标。操作已发出后再切回微信，无法保证撤销刚才的动作。

## 两轮实测

| 前台活动及原始记录 | 微信页面切换 | 任务期间输入字母 | 任务期间点击 | 全程收到 / 预期字符 | 全程鼠标按下 / 松开 | 全程切窗及粘贴 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [固定编辑器](evidence/windows/weixin42-fixed.json) | 6 | 422 | 85 | 455 / 455 | 91 / 91 | 0 |
| [双编辑器切换](evidence/windows/weixin42-switching.json) | 6 | 361 | 72 | 562 / 562 | 78 / 78 | 21 |
| **合计** | **12** | **783** | **157** | **1,017 / 1,017** | **169 / 169** | **21** |

- 两轮合计在后台任务期间监测 37.676 秒，采样 2,394 次。包含前后对照时段共采样 2,616 次。前台键入 849 个字符并粘贴 21 次、每次 8 个字符。两个编辑框分别全文核对。前台点击按编辑器分别检查接收窗口、顺序和次数。
- 测量中未检测到微信成为前台、外部前台事件、意外失焦、指针偏移、剪贴板序列号变化、按键错误或丢失点击。最长采样间隔 63 毫秒，最长输入间隔 95 毫秒。采样仍可能漏掉短暂变化，无法据此保证个人电脑零干扰。
- 每轮先用控件引用往返一次，再用精确名称往返一次，最后通过 `winback_goal` 和 `winback_advance` 往返一次。用固定的客户端决策测试正式规划接口，无需模型服务。确认拒绝重复使用 MCP 票据，拒绝“仅传输文件”“关闭”“保存”和“使用代理”的计划。
- **单独的用户接管对照**在上述测量结束、停止打字后进行。测试用户取得计划后按住鼠标并捕获指针，确认执行被拒绝、票据已失效且扫码页未变。松开后重新规划，主动切回微信。MCP 拦截执行，原生程序也独立拒绝此前尚未分发的计划。两轮都验证页面未变。测试宿主的键鼠模拟和主动切回代码不会编入客户端。

可核对 [固定前台任务](https://github.com/nanzhou02/WinBack/actions/runs/51991843104)、[切换前台任务](https://github.com/nanzhou02/WinBack/actions/runs/51992110257)和[同版回归任务](https://github.com/nanzhou02/WinBack/actions/runs/51992120198)。[回归记录](evidence/windows/weixin42-regression.json)覆盖 Chrome 普通窗口及应用窗口、经典记事本和 WPF。11 次动作均通过各自的界面验收，前台收到 940 / 940 个字符。三个任务使用[同一版代码](https://github.com/nanzhou02/WinBack/tree/17dc97e7862c70b36d5bee74ebb632a1b4ea98b4)。从仓库根目录运行 `python -B tests/verify_windows.py` 可离线检查已存记录。要比较实测源码摘要，请在 [df96e67](https://github.com/nanzhou02/WinBack/tree/df96e67) 使用 `--source`。当前 0.6 代码有变动，不属于当时的真机验证。手动重跑选项见 [Windows 同桌面测试](WINDOWS.md#复核和重跑)。

## 原因和边界

[旧调用记录](evidence/windows/weixin-clicks.json)显示 `LegacyIAccessible.DoDefaultAction` 返回后，微信登录页没有可验证的变化。[普通 Invoke 的诊断](https://github.com/nanzhou02/WinBack/actions/runs/51982897818)还让微信抢过前台。实测发现代理设置在原窗口内替换了页面，不能只看新窗口数量来判断效果。

[新路径](../windows/Weixin.cs)检查用户的面板授权、进程与窗口身份、文件版本、Qt 窗口类和组合控件。只有匹配完整页面的唯一按钮可以取得操作计划。点击前重新核实控件标识、边界、客户区、前台状态和鼠标占用。坐标由当前 UIA 按钮中心换算，调用方不能传坐标、句柄或消息。程序仅向授权窗口发送一次限时按下和松开，不移动系统指针，不请求前台，不使用剪贴板。发现可能已提交但没有核实结果时停止并尝试撤销授权。[会话服务](../bridge/windows_live.py)还会重新扫描同一授权窗口，确认原按钮消失、相反页面的导航按钮出现。

| 诊断发现 | 处理 |
| --- | --- |
| [“仅传输文件”出现 Edge 前台事件](https://github.com/nanzhou02/WinBack/actions/runs/51990788328)，未确认微信切换页面 | 禁止该入口。即使采样时编辑器仍有焦点，也不计为成功 |
| [“关闭”让窗口消失](https://github.com/nanzhou02/WinBack/actions/runs/51990809441) | 原授权随窗口失效，不作为可逆导航开放 |
| [早期切窗试验](https://github.com/nanzhou02/WinBack/actions/runs/51990362313)出现 2 次指针偏移和 1 次输入错误 | 该轮未通过。未确定偏差来源。调整模拟用户的编辑器布局，让移动与点击分开进行，保留零偏差验收条件，重新运行完整测试 |

两台主测试机使用英文控件名。[另一次语言测试](https://github.com/nanzhou02/WinBack/actions/runs/51992267861)将临时用户的区域和首选语言设为简体中文。该活动会话仍报告 `en-US` 显示语言，微信仍显示英文按钮，未计入上表。中文名称按“网络代理设置”“返回”等识别，仅通过中文控件模拟测试。未覆盖其他微信版本、已登录会话、联系人、聊天、文件传输、Windows 10/11、不同显示缩放或个人输入法。经典微信 3.9 登录窗口的只读保护保持不变。
