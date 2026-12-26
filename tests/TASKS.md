# AI 跨软件任务与前台输入实测

本文保留初版四轮决策和证据。加入 `checks` 后的独立复核、重新执行与新任务见[本轮回归](P0.md)。

在 Debian 13 上运行了五款真实图形软件。四轮实时决策共 40 个回合、50 个底层动作，导出五份文件。MCP 客户端运行期间，测试前台向独立的 Mousepad 输入了 **7,061 次按键**，其中 **5,405 次**在规划任务开始与结束之间。逐字核对一致，未检测到失焦、活动窗口改变、计划外指针移动或剪贴板异常。

这些结果只覆盖本次 Linux 隔离环境。前台是测试程序持续操作的真实编辑器。整个过程没有向用户物理桌面发送输入，也没有在 Windows 真机上运行。

## 四轮实时决策

| 场景与原始记录 | 决策接口 | 回合 / 动作 | 核验结果 |
| --- | --- | ---: | --- |
| [达到优惠门槛的报价](evidence/agent-quote) | MCP Sampling | 7 / 9 | 纸盒 23 × 30、贴纸 31 × 20，合计 1,310 元，九折免运费。[应付 1,179 元](evidence/agent-quote/jobs/quote.md) |
| [未达到优惠门槛的报价](evidence/agent-quote-small) | 客户端逐轮决策 | 7 / 9 | 纸盒 16 × 30、贴纸 13 × 20，合计 740 元，按原价加 42 元运费。[应付 782 元](evidence/agent-quote-small/jobs/quote.md) |
| [库存纠错和发货](evidence/agent-dispatch) | MCP Sampling | 14 / 19 | [纠正两处状态](evidence/agent-dispatch/jobs/corrected.csv)，保留 R22 暂缓。可发 53 件，至少 7 箱。[发货清单](evidence/agent-dispatch/jobs/dispatch.md) |
| [核对设置与撰写指南](evidence/agent-guide) | MCP Sampling | 12 / 13 | 读取 Xfce 五项开关，用 FLTK 截图核实 `OPTION_DND_TEXT`。两个 Mousepad 窗口间往返核对，保存[中文指南](evidence/agent-guide/jobs/guide.md) |

- **报价**　两轮使用独立的模拟询价单。客户端先将数量与单价写入 L3afpad。模型从编辑器读数据，向 MATE 计算器输入公式，按 `result` 读取显示值后再决定第二次算式。两轮分别使用 `1310*9/10` 和 `740+42`。Mousepad 编写结果并通过真实的另存为弹窗保存。
- **库存**　L3afpad 的查找框需要按键事件才能启用查找按钮。模型向当前有焦点的空框输入 `raedy`，用 AT-SPI 设置替换值 `ready`，勾选一次性替换，读取 `2 strings replaced` 后确认。保存 CSV，计算可发件数和装箱数，再在另一款编辑器中写发货清单。[弹窗与读数记录](evidence/agent-dispatch/jobs/decisions.json)
- **指南**　模型只选择 Xfce 的两个页签。FLTK 没有可用的无障碍桥，按唯一 OCR 词 `Drag` 进入拖放分类。OCR 漏掉标识，模型请求了[当轮截图](evidence/agent-guide/jobs/view-04.png)。随后给第一个窗口写检查记录，在同进程第二个窗口写草稿，切回第一窗口核对，再切回第二窗口定稿。核验器对照两次切换前后的文本和窗口 ID。[操作记录](evidence/agent-guide/jobs/client.json)
- **文件**　每次保存包含打开保存框、写入文件名、点击保存及校验留存四个动作。核对父窗口、回到原文档后的标题、预期正文和磁盘文件的 UTF-8 字节及 SHA-256。普通点击的 `verified:false` 表示只确认了提交，随后还要检查界面和具体结果。

## 模型和测试客户端各做了什么

使用官方 Python MCP SDK 1.30.0 的 `ClientSession` 连接仓库的 stdio 服务。测试驱动[agent_live.py](agent_live.py)负责生成合成输入、登记应用、给出目标与权限，运行结束后复制文件、截图并检查会话关闭。报价和库存的数量随机生成，第二笔报价限制在小额范围内。

本次对话中的 Codex 助手担任决策模型。每次从测试客户端的本地文件交换目录读取一轮真实观察，必要时查看当轮窗口截图，写回一个 JSON 决策。三轮通过 `sampling/createMessage` 请求和返回决策，另一轮用 `winback_goal` 加 `winback_advance`。客户端标识 `host-assistant` 用于区分模型响应和回放。WinBack 没有内置语言模型，也没有替用户选择外部模型服务。

测试用的应用名单、业务目标、样本和结果断言仅在 `tests` 内。生产服务负责通用权限、观察、窗口路由和执行。[verify_agent.py](verify_agent.py)在运行结束后独立复算数字、检查界面与文档，按这批材料的格式严格验证。它不能认证模型身份，也不能评估任意新任务的成功率。

## 前台监测

| 场景 | 前台时长（秒） | 输入样本 | 客户端期间 | 规划任务期间 | 计划移动 | 失焦 / 活动窗口变化 / 意外移动 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 报价，移动 | 65.152 | 1,274 | 1,255 | 872 | 97 | 0 / 0 / 0 |
| 小额报价，静止 | 75.068 | 1,534 | 1,510 | 1,104 | 0 | 0 / 0 / 0 |
| 库存与发货，静止 | 96.058 | 1,976 | 1,972 | 1,577 | 0 | 0 / 0 / 0 |
| 指南，移动 | 120.233 | 2,340 | 2,324 | 1,852 | 179 | 0 / 0 / 0 |
| 合计 | 356.511 | 7,124 | 7,061 | 5,405 | 276 | 0 / 0 / 0 |

客户端刻意继承模拟前台的显示地址和认证环境。每轮有三个后台应用，分属三个独立 Xvfb 和 D-Bus，显示服务与前台的 PID 均不同。每个动作都在前台按键时间线内。前台同时监测焦点事件、活动窗口、指针坐标和剪贴板所有者。输入前复制标记，结束时再次粘贴，比较预期和实际保存字节。

输入间隔中位数为 45.22 至 46.87 毫秒，单次最大间隔为 283.38 毫秒，其中包含驱动程序和系统调度时间。不能从这些数字推断人的键盘延迟或排除资源竞争。独立显示隔离输入，文件权限、网络、CPU 和内存仍共享。

## 调试中遇到的中止

- 首次报价在写出文件后等待模型超时，任务标为中止。改用新样本重测，未重放状态不明的保存操作。
- Xfce 将主窗口声明为对话框。增加对启动窗口身份、标题和非模态状态的校验，并让任务显式授权该类型。
- 初次核对拖放选项时 OCR 缺少完整标识，停止生成指南。加入按轮申请截图后重测。
- 旧版单窗口客户端操作 Xfce 设置管理器时缺少窗口引用。对唯一且身份、标题仍与启动时相符的非模态主界面保留兼容路径，重跑五款通用软件通过。

上表只统计完成且通过独立核验的四轮。开发期间的中止和回放没有计入四轮数据。额外的真实应用测试见 [test_multi_window.py](test_multi_window.py)，用两个独立 Mousepad 实例检查跨会话引用、旧控件、弹窗阻塞、旧票据及取消后的内容。

## 最终版本的回归检查

补齐窗口兼容性、保存前重读来源和跨应用弹窗检查后，把四轮原始决策交给新开的真实应用重放。每轮都交换了规划接口和鼠标条件。四次重放的前台并发按键合计 4,238 次，内容与预期一致，窗口焦点、鼠标和剪贴板检查均通过。重放验证了执行端，不计作新的模型规划。

| 原始样本 | 回放接口 | 前台 | 执行动作 | 客户端期间按键 |
| --- | --- | --- | ---: | ---: |
| 报价 | client | 静止 | 9 | 857 |
| 小额报价 | sampling | 移动 | 9 | 839 |
| 库存与发货 | client | 移动 | 19 | 907 |
| 指南 | client | 静止 | 13 | 1,635 |

旧版五款通用软件的 10 个操作和 16 项拒绝检查、四个预设任务的 14 个步骤和 11 项拒绝检查也已在移动条件下重新通过。原始基准分别见[通用操作](GENERAL.md)和[预设任务](README.md)。

## 离线复核与重新运行

从仓库根目录执行，复核现有记录只需 Python 标准库。

```bash
for name in quote quote-small dispatch guide; do
  python3 -B tests/verify_agent.py "tests/evidence/agent-$name"
done
```

每轮的 `front` 包含输入 CSV、预期与实际文本、前台截图及报告。`jobs` 包含输入、逐轮观察与决策、动作时间线、文件摘要、应用截图和产物。测试均使用合成数据。导出记录时排除工作目录、临时交换文件、会话令牌和日志。

重跑需要 [Linux 依赖](../linux/README.md)、[MCP 环境](../MCP.md) 和 Debian 的 `l3afpad`、`xfce4-settings`、`fltk-options`。本机部分应用由 Debian 包解压至临时目录，通过 PATH 和动态库路径使用。英文界面、版本、字体和主题会影响快捷键、控件和 OCR。

以下命令在新建的隔离环境中使用记录的模型决策重新操作真实软件。它可检查服务和真实界面的兼容性，不涉及新的模型决策。只对可信的合成测试材料使用 `--replay`。

```bash
run=$(mktemp -d)
mkdir "$run/front"
/usr/bin/python3 -B linux/mcp_sentinel.py --timeout 720 --moving --out "$run/front" -- \
  "$PWD/.venv/bin/python" -B tests/agent_live.py dispatch --out "$run/jobs" \
  --mode client --replay "$PWD/tests/evidence/agent-dispatch/jobs"
python3 -B tests/verify_agent.py "$run"
```

测试新模型时删去 `--replay` 和对应路径，使用 `--mode sampling` 或 `--mode client`。测试宿主读取 `jobs/exchange/NN-request.json`，若有 `image_app` 同时读取 `jobs/view-NN.png`。在 85 秒内将单个 JSON 决策原子写入 `jobs/exchange/NN-response.json`，等待下一轮。`quote` 可加 `--small-order` 生成较小数量。常规使用按[任务说明](../TASKS.md)连接 MCP 客户端，无需此文件交换驱动。

```bash
/usr/bin/python3 -B -m unittest discover -s linux
WB_TEST_XVFB=1 .venv/bin/python -B -m unittest discover -s tests
```
