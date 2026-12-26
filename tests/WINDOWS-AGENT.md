# 在同一个 Windows 桌面用 Codex 运行 WinBack

2026 年 12 月 26 日（UTC）在两台 GitHub 标准临时 Windows Server 2022 测试机上，**6 个案例通过，8 次执行全部回读成功**。两次作业使用[同一份代码](https://github.com/nanzhou02/WinBack/tree/8be2e6e90fae8b56f4be52de0925afd603dc269a)。第二次作业中的微信和 Office 与第一次作业中的 Chrome 和 WPF 分开运行。每个程序分别注册和授权，未做登录、发消息、文档编辑或多程序联动作业。

## 三项 P0 的结果

| 能力 | 现场验证 |
| --- | --- |
| 一键接入与自检 | 在未启动面板时正确识别 `panel_closed`。六个全新 CLI 配置均通过注册、自检和 MCP 连接。先查服务状态，再核对目标授权、别名、进程、窗口与控件。覆盖的是一键接入脚本的命令行入口。 |
| 单次提交与结果回读 | Chrome 写入 `WB-17-中文` 后点击一次，等候异步回执 `Confirmed WB-17-中文 #1`。微信的同一窗口由登录页进入代理页，再返回登录页。Office 的 `View` 从未选中变为选中。检查 Chrome 和三款 Office 已完成的目标，均返回 `already_satisfied`，不再出票。 |
| 字段授权与本机确认 | Chrome 上拒绝未授权写入和模拟发送，隐藏标题、私有字段和无关标签。将任务权限再缩至单一回执字段后完成核对。WPF 填好 `WB-001` 后，受控的“查询”进入 `pending`，取消后仍显示“等待查询”。没有代用户确认。人工批准后执行、拒绝、过期和内容变化路径另有[模拟测试](test_agent_safety.py)。 |

微信使用英文版 `4.2.2.13` 的登录页，只操作 `Network proxy settings` 和 `Back`。独立的按住鼠标、主动切回微信测试均拦截了提交，且旧票据不能再用。Office `16.0.20326.20498` 仅用查看器模式，未激活。三款应用都通过了进程绑定的只读内容标记检查，测试文件的 SHA-256 均未变化。Chrome `159.0.8154.59` 使用离线合成表单。桌面应用、CLI 和 WinBack 均为实际进程，编辑器输入与测试数据由程序生成。

## 前台有没有被打断

| 程序 | 执行次数 | 全程字符 | 全程点击 | 全程切窗与粘贴 | 执行调用内按键 | 执行调用内点击 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Chrome | 2 | 1,910 | 265 | 73 | 145 | 30 |
| WinBack Demo（WPF） | 1 | 1,135 | 158 | 43 | 72 | 15 |
| 微信 | 2 | 1,364 | 189 | 52 | 101 | 20 |
| Word | 1 | 926 | 129 | 35 | 100 | 20 |
| Excel | 1 | 1,473 | 205 | 56 | 248 | 50 |
| PowerPoint | 1 | 964 | 133 | 37 | 94 | 19 |
| **合计** | **8** | **7,772** | **1,079** | **296** | **760** | **154** |

全程监测 268.799 秒。5,404 个单字符按键加上 296 次粘贴的 2,368 个字符，与两个编辑器收到的完整文本逐字匹配。所有点击都在预期窗口收到按下和抬起。16,902 次前台采样结合前台窗口事件、失焦事件和剪贴板序列号，未记录到意外切窗、失焦、指针偏移、剪贴板变化或误点。仅统计 8 次执行调用的时间段，仍有 2,391 次采样、760 次按键、42 次切窗和 154 次点击。

最大采样间隔为 220 毫秒，模拟按键最大间隔为 110 毫秒。数据无法排除遗漏的瞬时变化或资源竞争，不能推断个人 Windows 10/11、输入法、不同版本、登录后聊天或其他应用都不会受影响。

## 修复和证据

- **Windows 大型窗口。** 此前字段过滤和单步验收只取到普通观察的第一页，超过 80 项就会因列表不完整而拒绝。现在在服务内部检查完整的、有上限的原生扫描，核验唯一性，再返回授权控件。普通分页、原生扫描上限与不完整时拒绝的规则仍然保留。Word、Excel、PowerPoint 的测试窗口分别有 132、560、147 项可见控件，给 Codex 的每次观察只有 `View` 一个控件。[回归测试](test_agent_windows.py) 还覆盖目标出现在第 562 项之后和重复标识。
- **[首轮诊断](https://github.com/nanzhou02/WinBack/actions/runs/52002292939/job/160785141390)。** 首次 Chrome 读取只看到部分控件，未找到用于测试隐私的字段。WPF 规划时工具名与动作名参数冲突。测试程序现在等待合成表单就绪，并将工具名改为仅限位置参数。此轮未完成，不计入通过数据。
- **[Chrome 与 WPF 作业](https://github.com/nanzhou02/WinBack/actions/runs/52002574124/job/160786054773)** 对应[脱敏记录](evidence/windows-agent/forms.json)，共 40 次 MCP 调用、9 次现场选择。
- **[微信与 Office 作业](https://github.com/nanzhou02/WinBack/actions/runs/52002920260/job/160787151025)** 对应[脱敏记录](evidence/windows-agent/apps.json)，共 42 次 MCP 调用、10 次现场选择。

## 测试怎样运行

- **操作决定由当前 Codex 会话作出。** Codex 阅读了项目里的 [WinBack Skill](../.agents/skills/winback/SKILL.md) 和 Windows 操作约束。临时机上运行官方 Codex CLI `0.172.0-alpha.2`，每个程序使用全新的 `CODEX_HOME`。`winback_connect.py --register` 注册生产版 MCP，`skills/list` 检查项目 Skill 的路径、启用状态和来源，`mcpServerStatus/list` 核实 12 个工具，`mcpServer/tool/call` 实际调用 WinBack。没有给测试机配置模型密钥。这次未测试 Windows 端的模型能否从自然语言自动触发 Skill。
- **每个决定都来自当时的界面。** [测试程序](windows_lab/agent.py) 固定测试数据、允许的动作和验收条件。它通过同一仓库的 GitHub Check 发布过滤后的可选操作。Codex 看过目标和效果后先选动作，再审查实际执行方式和票据状态。每条回应用一条文件树不变的 Git 提交记录。没有收到有效选择就停止。不能通过此通道下发任意文本、命令、坐标、窗口句柄、网站或本机确认。拒绝越权、检查重复计划、核验文件和模拟用户接管属于测试断言。
- **前台与后台共享主桌面。** 先启动临时应用，再让两个前台编辑器开始打字、切换、移动鼠标、点击和粘贴。前台程序负责生成这些输入，WinBack 不使用这些输入操作后台。每次 MCP 调用前后读取四个计数器，依次为按键、前台采样、切窗和鼠标抬起。每次 `execute` 都要求按键和采样增长。监测还包括前台窗口事件、编辑器失焦、光标位置、剪贴板序列号、完整文本和点击落点。
- **分开统计。** 监测全程含就绪检查、等待决定、执行、回读和收尾。调用内计数只覆盖 `winback_execute` 请求到返回的时间段，包含最终检查和效果回读。测试前安装、程序首次启动和主动接管试验不计入无干扰数据。微信接管测试有意把微信切到前台，用来验证用户优先。

## 如何复核

在完整仓库根目录运行以下命令。只需要 Python 3.11 或更新版本的标准库，不会启动 Windows 应用或占用 Actions 额度。

```sh
python -B tests/verify_windows_agent.py
python -B tests/verify_windows_agent.py --source
```

第一条检查任务集合、工具顺序、计划和回读结果、权限及前台计数。第二条还会对照本地 WinBack、工作流、测试程序、CLI 桥接代码和项目 Skill 的源码摘要。运行记录中的 `response` 是决策提交 SHA，`time` 是对应提交的 UTC 时间。打包前逐条核对了提交消息、相同的文件树和连续的父提交。已有完整 Git 历史且包含 `lab/codex-windows-20261226` 的本地副本还可运行 `python -B tests/verify_windows_agent.py --source --git`，在本地对照全部 19 条响应提交。源码压缩包不含 Git 历史，可以省略 `--git`。离线复核只能核对记录内部的一致性，无法独立认定决定者身份。GitHub 原始作业链接供有权限的仓库成员在保留期内交叉核对。

### 手动重测

[Windows desktop lab](../.github/workflows/windows-desktop-lab.yml) 只接受手动启动。选择 `agent` 和 `chrome,demo` 即可测试合成表单。微信登录页使用 `wechat-click`。只有明确同意在这台临时机上为查看器模式接受 Microsoft 365 Apps 许可时，才可勾选 `viewer` 并指定 Office 案例。这些作业会消耗 GitHub Actions Windows 额度。测试机不登录用户账号、不激活 Office，测试完即销毁。

[交互通道](windows_lab/review.py) 只用于这组临时测试。需要能读取检查结果、能向该仓库推送响应的操作者。每一轮只接收同一运行编号、序号、随机标识和相同 Git 文件树上的一条选择。通过下列方式在已配置 GitHub CLI、Git 和 jq 的本地 Bash 终端操作。每个新运行只初始化一次。

```sh
read -r -p 'Actions run ID: ' run
[[ "$run" =~ ^[0-9]+$ ]] || exit 1
sha=$(gh run view "$run" --json headSha --jq '.headSha') || exit 1
tree=$(git rev-parse "$sha^{tree}") || exit 1
parent=$sha
```

查看这一轮 Check 的 `output.summary`。如果状态仍为 `starting` 或 `checking`，只重新读取，不能重发上一条选择。

```sh
data=$(gh api "repos/{owner}/{repo}/commits/$sha/check-runs" |
  jq -er --arg name "WinBack Skill $run" '.check_runs[] | select(.name == $name) | .output.summary | fromjson')
printf '%s\n' "$data"
```

仅在 `choose` 时，根据刚才的观察选一项，`stop` 会终止案例。不要把响应分支合入产品代码。第一个响应的父提交为本次测试的版本，后续响应依次延续。若收到提交失败、相同序号或过期提示，停止并核对远端状态。

```sh
respond_winback() {
  local choice prompt answer
  prompt=$(jq -er --arg run "$run" 'select(.phase == "choose" and .run == $run) | .prompt' <<<"$data") || return 1
  [[ "$prompt" =~ ^WB-${run}-[0-9]+-[a-f0-9]{20}$ ]] || return 1
  read -r -p 'Choice: ' choice
  [[ "$choice" =~ ^[a-z-]{1,20}$ ]] || return 1
  jq -e --arg c "$choice" '($c == "stop") or (.choices | index($c) != null)' <<<"$data" >/dev/null || return 1
  answer=$(git commit-tree "$tree" -p "$parent" -m "$prompt $choice") || return 1
  git push origin "$answer:refs/heads/lab/wb-answer-$run" || return 1
  parent=$answer
  data=''
}
respond_winback
```

每次读取到新序号时再调用 `respond_winback`。单轮等待上限 47 秒，未收到回应不会执行默认动作。测试机发出提示后无法替操作者批准敏感请求。
