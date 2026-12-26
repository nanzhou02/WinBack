# 在本机 Codex 中试用 WinBack

仓库已内置[项目级 Skill](.agents/skills/winback/SKILL.md)。打开仓库不会安装服务，也不会向 Codex 授予窗口权限。MCP 0.6 的[自检、字段授权与独立确认](AGENT.md)适合需要处理真实业务字段的场景。

## 第一次在 Windows 上使用

1. 将完整压缩包解压到新的可信目录。在安装了 Codex 的 **Windows 本机**打开解压后的 **WinBack 根目录**。该目录下应有 `.agents`、`windows`、`winback_mcp.py` 和本指南。不要只打开 `windows` 子目录。若只下载了 Skill 小包，请将其中的 `.agents` 合并到已有的 WinBack 根目录，保留原有其他技能。
2. 在 Codex CLI 或 IDE 输入 `/skills`，应能找到“WinBack 后台操作”。以下以 `$winback` 开头的内容发在 **Codex 对话框**。如果只想检查接入情况，到这里发下面这句就够了。

   > $winback 检查这台电脑上 WinBack 可以用哪些方式。不要启动应用、扫描窗口或修改设置。

3. 要试操作，双击 `windows\Connect-Codex.cmd`，用普通用户在本机打开面板和 Codex CLI。首次使用会编译，已有面板时不会重新授权。没有 CLI 时，用本地 Codex 客户端打开项目。升级后先关闭旧面板，用 `windows\Start.cmd` 重新编译。需要 .NET Framework 4.8、编译器和 WPF。单窗口示例无需 Python、MCP、管理员权限或虚拟机。也可以在同一台电脑的 Codex 中明确要求它执行这一步。

   > $winback 从当前 WinBack 项目编译并打开授权面板，等我手动授权。不要选择窗口或修改系统设置。

4. 在面板点 **打开演示**，确认选中了 **WinBack Demo**。只勾选 **允许填写和点击**，点 **授权操作**。“Codex 指引”可以显示一段可手动复制的安全提示。保持面板开启，演示窗口不最小化，切回 Codex。此前已打开过演示时，请先手动重置到“等待查询”。
5. 将下列一句话发给 Codex。这里用的是离线虚构记录。

   > $winback 在已授权的 WinBack Demo 中查询 WB-001，读回结果。不要切换前台，不要重复点击。没法验证就停止。

   成功时，演示中的 `Result` 应变为 **已找到 WB-001**。可以对照演示窗口核实。用户主动切回目标、授权到期、权限不足或目标程序自身抢焦点都可能让动作停止。只看到“提交成功”不能判定查询成功。

在同一次有效授权内，后续任务可以继续用一句话描述目标和验收标准。用完点 **停止授权**。更换窗口或权限需重新授权。面板最长授权 30 分钟。需要展示界面、勾选权限或首次编译的步骤仍然由用户控制。

## 何时接入 MCP

- 已有非敏感 Windows 单窗口，用户同意整窗可见且只需读取或简单操作，可直接由支持本地命令的 Agent 调用 `windows\bin\WinBack.exe`。
- 多窗口、跨应用、绑定弹窗、任务验收或 Linux 私有桌面，需要[本机 MCP 配置](.agents/skills/winback/references/setup.md)。如果已经登记了 WinBack MCP，会优先使用该服务，请确保它指向本机项目和正确面板。不要同时配置多个同名实例。
- Linux 的示例需要登记 `editor`、允许目标规划、安装 Mousepad 和图形依赖。配置完成后可试下句。

  > $winback 用 editor 新建一个可以丢弃的独立测试窗口，先写入“WinBack 后台测试 7319”，读回后保留原文并追加一行“第二行”。核对两行全文，成功后关闭这个测试实例，不要保存文件。

- 云端对话不会通过 Skill 自动连到个人电脑。其他支持 stdio MCP 的 Agent 可以接同一服务，是否识别 `SKILL.md`、安装目录和调用方式取决于客户端。
- 目前微信 4.2.2.13 的登录界面只实测了打开“网络代理设置”和“返回”两项。不要用登录、发消息、付款或真实客户数据做首次测试。

## 故障与撤销

找不到 Skill 时确认路径是 `WinBack/.agents/skills/winback/SKILL.md`，再重开项目。没有工具时看[接入诊断](.agents/skills/winback/references/setup.md)。面板被拒绝时先核对授权、前台和标题。状态不明不要反复提交。

只想停用 Skill 时，移出项目内的 `.agents/skills/winback` 目录即可。若另行登记过 MCP，需要按[接入诊断](.agents/skills/winback/references/setup.md)单独移除。不要删除其他技能或已有配置。

[WinBack 使用说明](README.md) · [Windows 操作边界](windows/README.md) · [多窗口说明](windows/TASKS.md) · [Windows 上的 Codex 实测](tests/WINDOWS-AGENT.md) · [Windows 基线](tests/WINDOWS.md) · [微信实测范围](tests/WEIXIN.md)
