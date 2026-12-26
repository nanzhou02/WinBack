# 五款新软件的通用会话联测

**两轮各完成 10 个动作和 16 项拒绝检查。** MCP 客户端运行期间，独立的前台 Mousepad 一共输入 2,194 个字符，含换行。未检测到错字、丢字、失焦、意外移动、剪贴板所有者变化或粘贴内容差异。结果适用于本次 Linux 隔离测试。

## 实际运行的应用

在 Debian 13 上用官方 MCP Python SDK 客户端连接生产 stdio 服务。五个程序均未加入内置任务表。测试客户端针对每个应用设置验证目标，通过实时返回的控件引用、名称、OCR 或画面来执行。服务只接收通用指令和本机登记的程序路径。每款软件两步操作使用同一进程、同一窗口，切换应用时更换私有显示服务。

| 应用 | 连续操作和结果 | 现场记录 |
| --- | --- | --- |
| L3afpad | 发现可写多行文本框，连续两次写入中英文。每次重新探测并回读，逐字匹配 | [文字与步骤](evidence/general-moving/jobs/client.json) |
| Xfce 设置管理器 | 通过控件名称填入 Keyboard，按新引用清空搜索框，分别读回查询词和空串 | [筛选结果](evidence/general-moving/jobs/search.png) |
| GTK Icon Browser | 通过单选按钮选中 Symbolic，再切回 Normal，核对两次选中状态。该应用来自 GTK 官方示例包 | [图标窗口](evidence/general-moving/jobs/icons.png) |
| Xfce 辅助功能 | 选中 Keyboard，发现 Sticky Keys，再选中 Mouse，未启用系统辅助选项 | [键盘页](evidence/general-moving/jobs/keyboard.png) |
| FLTK Options | 无 AT-SPI 桥。按当前截图中 Print 的位置切到打印页，再按唯一 OCR 单词 Drag 定位另一分类。分别读到 PRINTER 和 OPTION_DND_TEXT | [初始](evidence/general-moving/jobs/options-before.png) · [打印](evidence/general-moving/jobs/options-print.png) · [拖放](evidence/general-moving/jobs/options-drag.png) |

同一个 `click` 请求在单选按钮和页签上自动选择 AT-SPI 的 `select`，在 FLTK 的 Drag 标签上选择 OCR 与私有 XTEST。另一次 `point` 使用本轮截图的标识和实测文字位置。两次指针操作都只标记为已发出，结果通过后续画面复核。测试没有调用通用拖动手势，Drag 只是页面中的英文标签。

调试时，仅用稀疏文本识别曾漏掉打印页面左侧的 Drag，操作在计划阶段被拒绝。合入另一种版面识别后重新跑完以下两轮。移动和静止轮对该词的最终置信度均约为 96.5。没有降低 75 分的阈值，也没有在点击失败后换方法重复操作。

## 前台输入核对

| 指标 | [移动鼠标](evidence/general-moving) | [静止鼠标](evidence/general-stationary) |
| --- | ---: | ---: |
| 采样秒数 | 53.939 | 52.975 |
| 全部按键字符，含启动和结束边界 | 1,092 | 1,118 |
| 严格位于 MCP 客户端运行时段内 | 1,087 | 1,107 |
| 主动移动鼠标次数 | 83 | 0 |
| 意外移动、失焦、活动窗口变化 | 均为 0 | 均为 0 |
| 粘贴标记、最终文本逐字节匹配 | 通过 | 通过 |
| 模拟按键发送间隔中位数 | 45.33 毫秒 | 44.36 毫秒 |
| 最长发送间隔 | 266.71 毫秒 | 187.70 毫秒 |
| 操作完成时间所在按键间隔的最大值 | 94.63 毫秒 | 54.47 毫秒 |

用一个独立的 Xvfb 会话充当前台，运行真实 Mousepad，模拟持续输入。MCP 客户端刻意将这个显示地址和认证环境传给服务。WinBack 为每个新应用另建 Xvfb、临时 HOME 和 D-Bus。脚本对照显示名称和服务 PID，逐键检查焦点、指针坐标、剪贴板所有者，监测焦点与窗口事件，最后粘贴并保存核对。所有 20 个动作的完成时间都有前后按键记录。移动轮每 13 个字符在两个位置间移动一次。

每轮均拒绝未登记程序、客户端指定显示、只读别名、并发打开第二个目标、未授权截图、前台回退、重复票据、过期控件、已关闭会话、禁用按钮、跨应用引用、已选中的选项、同名控件、重复 OCR、窗口外坐标和失效画面。

**验证边界**　这是自动化 MCP 客户端和真实 GUI 的联测，未评估语言模型自由规划任务的成功率。前台使用模拟输入，发送间隔包含测试脚本和系统调度时间，无法推断真实键盘延迟或保证没有性能影响。没有连接用户的物理桌面，未实测 Windows。独立显示不会限制文件、网络或 CPU 使用，也无法防止第三方软件主动联系其他实例。

## 离线复核

在仓库根目录运行。只需 Python 3。脚本复核实测记录的进程与时间关系、读取结果、指针目的地、截图摘要和前台完整文本。此步骤不会重新启动应用。

```bash
python3 tests/verify_general.py tests/evidence/general-moving
python3 tests/verify_general.py tests/evidence/general-stationary
```

## 重新实测

先按 [Linux 依赖](../linux/README.md) 和 [MCP 安装](../MCP.md) 准备环境。Debian 的附加软件包为 `l3afpad`、`xfce4-settings`、`gtk-3-examples`、`fltk-options`。本次分别使用 0.8.18.1.11-4+b1、4.20.1-1、3.24.49-3、1.4.3-1。部分软件从 Debian 包解压至临时目录，通过 PATH 和动态库目录运行。版本、字体或主题改变可能导致识别结果和测试预期不同。

```bash
run=$(mktemp -d)
mkdir "$run/front"
/usr/bin/python3 -B linux/mcp_sentinel.py --out "$run/front" --moving -- \
  "$PWD/.venv/bin/python" -B tests/general_live.py --out "$run/jobs"
python3 tests/verify_general.py "$run"
```

静止轮另建目录，去掉 `--moving`。原始测试日志仅留在运行目录。可在核对后选用 `--export 新目录` 导出白名单内的合成数据。截图仍需人工检查隐私。

```bash
/usr/bin/python3 -B -m unittest discover -s linux
WB_TEST_XVFB=1 .venv/bin/python -B -m unittest discover -s tests
```

本轮 37 项 Linux 测试和 31 项 MCP 与进程管理测试通过，包含真实私有 Mousepad 进程的通信隔离与退出检查。[原有预设任务](README.md)的数字单独统计。
