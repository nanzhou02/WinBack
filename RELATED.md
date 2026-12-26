# 同类项目与技术选择

优先判断是否必须操作用户已经打开的那一个窗口。原窗口必须保留时，先检查控件、浏览器接口或定向窗口消息是否足以完成任务。若软件可以多开，或需要拖动、自绘画布和快捷键，可评估独立桌面。

下表来自各项目公开的 README 和部分源码。未安装或实测第三方程序。项目行为可能随版本变化，尤其要核对是否自动切回前台。

## 现有应用窗口

| 项目 | 适用场景 | 关键限制 |
| --- | --- | --- |
| [ok-use](https://github.com/ok-oldking/ok-use) | Windows。按窗口类型建议操作方式，控件动作可使用 Win32 消息和 MSAA | 纯后台使用时保持 `allow_focus_change=False`，不支持的操作需要停止。个别应用自身可能获得焦点 |
| [OpenSkydive-Windows](https://github.com/cyanseek/OpenSkydive-Windows/blob/main/README.zh-CN.md) | Windows。用 UI Automation、定向窗口消息和本地 OCR 处理普通界面 | 使用 `--background` 并禁用前台回退。某些拖动、组合键可能返回 `background_unsupported`。[后台输入实现](https://github.com/cyanseek/OpenSkydive-Windows/blob/main/src/BackgroundInput.cs#L430-L521) |
| [axuse](https://github.com/ctoldigital/axuse#background-by-default) | Windows 的 UIA/MSAA 和 Linux 的 X11/AT-SPI，提供跨平台控件操作 | 依赖应用暴露可操作控件。需要真实键鼠时应检查 `background` 参数 |
| [computer-use-linux](https://github.com/agent-sh/computer-use-linux#background-keyboard-delivery) | 在当前 Linux 桌面读取和操作应用，提供后台输入模式 | 文档指出部分情况下再次请求会进入前台。严格保持后台时要在首次告警后停止 |
| [Slipwing](https://github.com/narmi924/slipwing/blob/main/README.zh-CN.md) | 使用已登录的 Chrome，可让代理拥有自己的标签页，也支持单独浏览器配置 | 使用已登录的 Chrome 需要开启并允许调试连接。希望保持纯后台时应检查操作路径，避免退回桌面输入。[Chrome 文档](https://github.com/narmi924/slipwing/blob/main/skills/slipwing/chrome.md) |

## 单独启动工作区

| 项目 | 适用场景 | 关键限制 |
| --- | --- | --- |
| [agent-workspace-windows](https://github.com/agent-sh/agent-workspace-windows#limits) | 在同一登录会话里用 `CreateDesktop` 创建另一个 Win32 桌面，结合 UI Automation 操作新启动的程序 | WPF 可能需要软件渲染，右击、双击、拖动等受限。系统剪贴板仍属同一窗口站 |
| [Anode](https://github.com/skulitom/Anode) | 本机回环远程桌面子会话，独立屏幕、指针和键盘焦点，适合需要完整 GUI 的任务 | 要求支持远程桌面主机的 Windows 版本，不支持家庭版。初次设置需管理员并可能重启远程桌面服务。[配置影响](https://github.com/skulitom/Anode/blob/main/docs/SECURITY.md) |
| [agent-workspace-linux](https://github.com/agent-sh/agent-workspace-linux) | 独立 Xvfb + Openbox 或 Wayland 工作区，支持 AT-SPI、截图、键鼠和 MCP | 目标需在工作区中启动，文件和网络权限依旧属于当前用户。[X11 会话源码](https://github.com/agent-sh/agent-workspace-linux/blob/44e44cf21e5d3fa7bd87a269a6b6dba932997ab1/src/session/x11.rs#L162-L215) |

## WinBack 的侧重点

WinBack 目前适合验证一项具体操作能否保持前台输入完整。Linux 测试把按键时间、焦点、指针位置、粘贴结果和应用产物放在一起核对。Windows 的授权和路由需在实际目标软件中验证。对于已有成熟适配的应用，建议先按同一套前台连续输入测试比较现成方案。

## 本版实现参考

- [ok-use 的后台测试矩阵](https://github.com/ok-oldking/ok-use/blob/main/tests/background_matrix.py) 将目标窗口进入前台视为失败。WinBack 在另一个私有显示会话里运行真实编辑器，额外核对输入、鼠标轨迹、剪贴板和每一步的时间。
- [OpenSkydive 的后台输入](https://github.com/cyanseek/OpenSkydive-Windows/blob/main/src/BackgroundInput.cs) 区分后台支持和需要前台的动作。WinBack 在协议层拒绝客户端传入回退选项，Windows 端在提交时复核授权与焦点。
- [agent-workspace-linux 的 X11 实现](https://github.com/agent-sh/agent-workspace-linux/blob/44e44cf21e5d3fa7bd87a269a6b6dba932997ab1/src/session/x11.rs#L162-L215) 展示了独立显示和无障碍总线的组织方式。WinBack 由受限任务启动新进程，并在输入前复核 X 服务和窗口绑定。
- [官方 Python MCP SDK](https://github.com/modelcontextprotocol/python-sdk) 提供本版使用的 stdio 服务与测试客户端。上述桌面项目仅用于设计参考，不需要一并安装。
