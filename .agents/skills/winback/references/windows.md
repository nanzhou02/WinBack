# Windows 单窗口与微信

## 确定窗口

有 Windows 原生直连时，先用 `ready` 读取指定面板的有效状态，检查 `state`、`remaining_seconds` 和 `extended`。`extended=true` 需要多窗口 MCP。`child_probe_required` 需额外检查实际子会话。Windows MCP 可用 `winback_status({"target":"main"})` 自检默认面板，具名模式改为服务登记的别名。原生直连限非敏感的整窗授权任务，涉及字段限制或敏感操作时必须停止并交由受限服务处理。

只操作与本机授权面板同一用户、同一活动 Windows 会话中的目标。默认 `main` 面板一次选择一个窗口。用户选择目标、明确写入权限并保持面板开启，然后切回其他应用。主桌面写入前须有 `canAct=true`、`foreground.allowed=true`，目标不能是当前前台进程。在只读任务里不要要求写权限。

| 意图 | 无会话参数的 MCP | 本机原生 CLI |
| --- | --- | --- |
| 查看能力 | `winback_probe({})` | `probe` |
| 只读扫描 | `winback_observe({"view":"scan"})` | `scan` |
| 读字段 | `winback_observe({"view":"read","key":"K"})` | `read K` |
| 计划填入整段文本 | `winback_plan({"op":"set","target":"#Query","text":"WB-001"})` | `auto set '#Query'` |
| 计划点击 | `winback_plan({"op":"click","target":"#Search"})` | `auto click '#Search'` |
| 执行一次 | `winback_execute({"ticket":"T"})` | `run set '#Query' 'T' 'WB-001'` 或 `run click '#Search' 'T'` |

MCP 看 `probe`、`observation`、`plan` 和顶层 `ticket`。原生命令直接返回 JSON。原生读取看 `value`，单窗口 MCP 看 `observation.value`。程序与标题在扫描结果中核实。`K` 和 `T` 均为现场返回值。原生 CLI 在 `run set` 时传入文本，MCP 在计划时传入。不得混用两种票据。单窗口扫描结果的 `controls` 含 `key`、`id`、`name` 和 `actions`。`invoke` 对应计划的 `click`。普通标签读 `name`，只有可读值才用 `read`。单窗口 `set` 仅适用于不敏感的单行文本，最多 1024 个 UTF-16 代码单元。原生调用可能在进程参数中暴露文本。含有重复、禁用或截断的关键控件、`partial=true`、目标不一致或无权限时停止。

## 本地原生示例

仅在已确认项目根目录和授权后使用。下面以 PowerShell 为例。对于运行于仓库内的 Skill，`SKILL.md` 所在目录向上三级为项目根。全局安装的 Skill 必须另行定位可信的 WinBack 项目。使用独立参数和变量调用，不要拼接命令或使用 `Invoke-Expression`。每次都检查退出码、`ok` 及结果。任一步失败立即停止。

```powershell
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$exe = (Resolve-Path -LiteralPath '.\windows\bin\WinBack.exe').Path
& $exe probe
# 单独核对上一步的退出码、JSON 和用户授权后，再运行扫描。
& $exe scan
```

如果用户明确要求在刚重置的 WinBack Demo 查询 `WB-001`，先核对 `app=WinBackDemo`、`title=WinBack Demo`、`#Query` 可写，`#Search` 可点击，`#Result` 名称为“等待查询”。点击前先计划并写入 `#Query`，重新扫描后用新的可读 `key` 读回并核实。再为 `#Search` 取新票据，执行一次并重新扫描。只有 `#Result` 的 `name` 等于“已找到 WB-001”才报告成功。不要自动点击重置或重复查询。需要实时权限确认时保持用户原有审批。

常规主桌面 `uia` 和 `ocr-uia` 需要匹配的 `LegacyIAccessible` 提供程序。受限的 `win32-edit` 用于会话模式的标准多行编辑框。主桌面没有调用方指定坐标的 `point` 或 `drag`。专门授权的子会话需两侧同意，以实际 `session` 和 `canClick` 为准，不得自行启用。

## 微信限制

经典微信的 `WeChatLoginWndForPC` 在主桌面只读。微信 `Weixin.exe` 4.2.2.13 的登录页导航要求精确匹配当下的可点击按钮。

| 起始页面 | 按钮名称 | 必须核对的结果 |
| --- | --- | --- |
| 扫码页 | 网络代理设置 / Network proxy settings | `verified=true`，`page=proxy`，同一窗口出现可点击的返回按钮 |
| 代理页 | 返回 / Back | `verified=true`，`page=login`，同一窗口再次出现可点击的设置按钮 |

每次单独计划，确认 `route=weixin-button`、`provider=Weixin.WM_LBUTTONDOWN+WM_LBUTTONUP`。MCP 的页面在 `result.page`，原生命令在 `page`。不要操作二维码、“仅传输文件”、关闭、代理开关或保存。版本或页面无法确认就停下，不改用普通 Invoke。实际 Windows 验证使用英文界面，中文名称仅做过模拟检查。
