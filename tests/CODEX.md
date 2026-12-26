# 用项目 Skill 完成三次 Linux 跨应用任务

WinBack MCP 0.6.0 在 Debian 13 上完成了三个实际任务，共通过 **19 项事先声明的业务检查**。运行期间，专用前台收到了 3,412 次模拟按键。保存的文本、中文粘贴和计划内鼠标位置均符合预期，未记录到意外失焦或指针移动。

## 各轮结果

| 任务 | 后台应用 | 验收 | 同期按键 | 其中在执行或规划调用内 | 前台活动 |
| --- | --- | ---: | ---: | ---: | --- |
| [补货核算](evidence/codex-allocation/jobs/replenishment.md) | L3afpad、MATE Calculator、Mousepad | 5/5 | 1,131 | 189 | 64 次双编辑器切换和粘贴 |
| [输入与显示排查](evidence/codex-settings/jobs/input-display.md) | Xfce 键盘、Xfce 外观、Mousepad | 8/8 | 1,308 | 282 | 101 次计划内移动鼠标，持续打字并核对粘贴 |
| [订单核款草稿](evidence/codex-order/jobs/observed.json) | 离线 GTK 测试表单、MATE Calculator、L3afpad | 6/6 | 973 | 151 | 56 次双编辑器切换和粘贴 |
| 合计 | 三轮各有三个独立应用进程 | 19/19 | 3,412 | 622 | 120 次切换粘贴，101 次移动 |

1. 读取测试库存与冻结规则，按整箱向上取整。计算器回读 `5 × 115 + 5 × 73 + 26 = 966`。在 Mousepad 处理“另存为”，复核导出文件和原表。重复计划相同的初始文档时收到 `already_satisfied`，没有第二张票据。
2. 在外观程序选择字体页，用 `selected=true` 回读确认。只读收集两个设置程序的勾选项、字体和 96 DPI，保存排查单。任务中设置应用未获得编辑权限。
3. [离线表单](fixtures/order_form.py)每次启动随机生成订单号、件数和单价。点一次 `Lookup`，字段先变为 `Loading`，约 650 毫秒后变为 `Ready`。服务只读等待，重复计划跳过。规划器只看到订单号和明细。计算器先算 `37 × 45 = 1665`，再加运费 18，草稿回读合计 1683 元。受限应用没有导出文件。证据中的草稿是测试客户端从获准的界面读回的合成文本。

第三轮的标题、未授权字段和备注均有相同的虚构联系方式。检查了客户端 30 份回复、脱敏事件记录和两个测试日志，未检出该号码、隐藏标签或电话字段名。另在任务结束后向离线模拟的 `Send` 控件请求计划，未配置本机确认通道，服务在发票据前拒绝，状态仍为 `Ready`。没有申请真实审批或联系第三方。批准、拒绝、变更收件人、过期和重复提交由[独立测试](test_agent_safety.py)验证。

## Codex 的实际参与方式

- 本轮对话里的 Codex 阅读并应用[仓库 Skill](../.agents/skills/winback/SKILL.md)，选择现场唯一目标，每轮根据上一轮界面返回决定下一步。使用 `mode=client`，只在 `waiting` 时推进。未运行既定任务回放，也未另外调用计费模型。
- [测试客户端](codex_live.py)用临时配置运行 Codex CLI `0.172.0-alpha.2` 的 `app-server`。先经 `skills/list` 核实项目 Skill 的实际路径、作用域和启用状态，再通过 `mcpServer/tool/call` 连接真实 WinBack stdio 服务。它转发当前 Agent 的单次请求，记录时间和响应摘要，不生成下一步。CLI 没有收到独立推理任务，测试也不衡量它能否从无提示对话自动触发 Skill。
- 三轮共 71 次 MCP 请求。每轮从无目标状态检查开始，按别名确认可启动，再打开应用。客户端与测试前台使用同一 Xvfb。后台三个实例分别使用其他显示号、X Server 进程和应用进程。控件操作经过 AT-SPI，保存用的快捷键仅发往对应的私有显示。每轮结束后核对在用会话为零。
- 软件版本包括 Mousepad 0.6.3、L3afpad 0.8.18.1.11、MATE Calculator 1.26.0、Xfce Settings 4.20.1。使用的都是测试数据和临时实例。没有打开个人桌面、剪贴板或文档。

## 失败记录和对照

[首次试跑与对照摘要](evidence/codex-controls/before.json)保留了两类问题，均未计入成功结果。

- 首次试跑完成 17 次切换后，前台检查报告输入焦点异常。当时后台仅返回状态和打开实例的结果。去掉 WinBack，在纯前台对照的第 56 次切换也出现同类错误。记录显示目标编辑器顶层先获取焦点，内部输入控件尚未接手。修正后的[前台监测器](../linux/switch_typist.py)只在主动切换且焦点恰在目标顶层时等待最多 500 毫秒，期间不发键并继续核对目标、指针和剪贴板。其他异常仍会中止。[修正后的纯前台对照](evidence/codex-controls/front/report.json)完成 104 次切换及粘贴，单独统计。
- 设置工具把主窗口标记为对话框。旧判断错误地要求编辑权才能读取 DPI，目标以零次操作终止。修复限于登记过标题、启动时就存在、唯一且无父窗口的非模态主界面。新增只读回归测试，保留对子弹窗的限制。用全新的三个实例重测通过。

另有两项[真实 GTK 反向测试](test_agent_desktop.py)独立运行。第一项把整份表单收窄到唯一订单号，检查只读上下文和禁止发送。第二项把超时设为 100 毫秒，故意早于 650 毫秒的延迟回执。服务报告结果不确定并销毁票据，迟到的回执只能通过只读查询核实。[该组前台记录](evidence/codex-controls/gtk/report.json)的 194 次同期按键和 15 次鼠标移动均符合预期，不计入上表。准备好图形依赖后，可执行 `WB_TEST_XVFB=1 .venv/bin/python -B -m unittest discover -s tests -p test_agent_desktop.py`。

## 独立复核

在仓库根目录执行。仅需 Python 标准库，不使用桌面、凭据或网络。

```sh
python3 -B tests/verify_codex.py
python3 -B -m unittest discover -s tests -p test_codex_evidence.py
```

[复核程序](verify_codex.py)对照项目 Skill 的 SHA-256、任务动作、进程、显示号和时间线，重新计算货款、核对前台键序、粘贴、目标窗口、移动轨迹和文档字节。`concurrent_keys` 只统计测试客户端运行期间的按键。`keys_inside_calls` 进一步要求按键实际发生在 `winback_execute`、`winback_goal` 或 `winback_advance` 请求起止之间，且每次调用都有重叠输入。每个 `jobs/client.json` 的 `steps[].verified` 表示底层动作当时的直接回读。普通按钮还要结合 `condition_met` 或最终导出文件检查，不能把点击直接算作业务成功。

复核只验证记录内部一致性。采样不能排除两次采样间极短的变化，也没有测量整机负载、输入法、GPU 或任意第三方程序的行为。本轮没有使用真实 Windows 桌面。Windows 接口另在 Linux 上交叉编译，并用模拟 UIA、User32 和实际 C# 解析器检查。历史 Windows 数据见[桌面基线](WINDOWS.md)。

### 启动一次新的现场任务

先准备 [Linux 依赖](../linux/README.md)、Codex CLI 及安装了 `requirements-mcp.txt` 的项目虚拟环境。下例会创建可丢弃的测试前台和本地请求目录。仅限测试数据。

```sh
umask 077
run=$(mktemp -d)
mkdir "$run/front"
echo "$run"
/usr/bin/python3 -B linux/mcp_sentinel.py --out "$run/front" --switching --timeout 810 -- \
  .venv/bin/python -B tests/codex_live.py --out "$run/jobs" \
  --app incoming=l3afpad --app calculator=mate-calc --app report=mousepad --export report
```

在第二个终端将 `run` 设为上面输出的目录。等待 `jobs/ready.json`。当前 Agent 可按下例提交第一个只读请求。

```sh
printf '%s\n' '{"tool":"winback_status","args":{}}' > "$run/jobs/1.in"
mv "$run/jobs/1.in" "$run/jobs/1.request"
```

从 `1.response` 检查结果。后续编号逐次加一，始终先检查上一条回复，按 [Skill 会话流程](../.agents/skills/winback/references/mcp.md)现场选择下一步。不要重复提交结果不明的操作。完成时关闭自己的可丢弃实例，确认状态，然后在下一份请求写入 `{"end":true}`。如需测试订单表单，改用 `--app orders="$PWD/tests/fixtures/order_form.py" --app draft=l3afpad --app calculator=mate-calc --policy "$PWD/tests/fixtures/order-policy.json"`，去掉其他应用与导出授权。

原始收发文件含临时会话引用、正文和单次票据，禁止直接发布。新任务需要单独设计业务验收条件，以上离线核验器针对本次归档的数据格式和业务目标。
