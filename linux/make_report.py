"""Create the bundled offline report from the three tested scenarios and two controls."""

import base64
import csv
import html
import json
import math
import statistics
from pathlib import Path

from check_results import verify

root = Path(__file__).resolve().parent
ev = root / "evidence"
main = ["still", "moving", "repeat"]
controls = ["idle", "idle2"]
data = {run: verify(ev / run) for run in main}
names = ["静止指针", "移动指针", "静止复测", "空闲对照 A", "空闲对照 B"]
for run in controls:
    data[run] = json.loads((ev / run / "report.json").read_text())
    if (
        data[run]["mode"] != "idle"
        or not data[run]["ok"]
        or (ev / run / "expected.txt").read_bytes() != (ev / run / "foreground.txt").read_bytes()
    ):
        raise ValueError("invalid control")


def keys(run):
    with (ev / run / "input.csv").open() as fh:
        return [int(row["sent_ns"]) for row in csv.DictReader(fh)]


def quant(run):
    t = keys(run)
    gaps = sorted((b - a) / 1e6 for a, b in zip(t, t[1:]))
    return statistics.median(gaps), gaps[math.ceil(0.95 * len(gaps)) - 1], gaps[-1]


def grid():
    parts = []
    for name, run in zip(names, main + controls):
        fg = data[run].get("reference", data[run])["foreground"]
        m, p, hi = quant(run)
        parts.append(f"""<tr><th>{name}</th><td>{fg["samples"]}</td><td>{fg["planned_moves"]}</td>
        <td>{fg["elapsed_seconds"]:.1f} s</td><td>{m:.1f}</td><td>{p:.1f}</td><td>{hi:.1f}</td></tr>""")
    return "".join(parts)


def timeline(run):
    t = keys(run)

    def pos(ts):
        return (ts - t[0]) / (t[-1] - t[0]) * 100

    def line(title, bar, value):
        return f'<div class="line"><span>{title}</span><div class="track">{bar}</div><b>{value}</b></div>'

    ticks = "".join(f'<i style="left:{pos(ts):.2f}%"></i>' for ts in t)
    lines = line("前台按键", ticks, len(t))
    for i, task in enumerate(data[run]["reference"]["apps"] + data[run]["graphics"]["apps"]):
        start, end = pos(task["start_ns"]), pos(task["end_ns"])
        marks = "".join(
            f'<i class="mark" title="{html.escape(s["action"])}" style="left:{pos(s["time_ns"]):.2f}%"></i>'
            for s in task["steps"]
        )
        bar = (
            f'<div class="bar c{i // 2}" style="left:{start:.2f}%;width:{end - start:.2f}%"></div>'
        )
        lines += line(html.escape(task["name"]), bar + marks, task["concurrent_keys"])
    return f'<div class="timeline">{lines}</div>'


def img(file, caption):
    raw = base64.b64encode((ev / "moving" / file).read_bytes()).decode()
    return f'<figure><img alt="{caption}" src="data:image/png;base64,{raw}"><figcaption>{caption}</figcaption></figure>'


def detail(title, sub, content, show=""):
    return f"<details {show}><summary>{title}<small>{sub}</small></summary>{content}</details>"


total = sum(data[r]["reference"]["foreground"]["samples"] for r in main)
moves = data["moving"]["reference"]["foreground"]["planned_moves"]
high = max(quant(r)[2] for r in main)
rect = data["moving"]["graphics"]["apps"][1]["rect"]
label = data["moving"]["graphics"]["apps"][0]["steps"][0]
doc = html.escape((ev / "moving" / "document.txt").read_text())
result = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>WinBack Linux · 后台操作实测</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f2f5f5;color:#142f38;font:16px/1.7 system-ui,"Microsoft YaHei",sans-serif}}
main{{width:min(960px,94%);margin:30px auto}}header,section{{padding:clamp(18px,4vw,40px);border-radius:18px;margin:16px auto;background:white}}
header{{background:#0c3540;color:#f4fcfa}}header p{{color:#bddedc;margin-bottom:0}}h1,h2,p,figure{{margin:0 0 12px}}h1{{font-size:clamp(25px,4vw,39px);line-height:1.3}}
h2{{font-size:22px}}h4{{color:#96f2d3;letter-spacing:2px;margin:0 0 18px;font-size:12px}}strong{{color:#116557}}
.stats{{display:grid;grid-template-columns:repeat(4,1fr);margin:20px 0 4px;gap:10px}}.stats div{{border-top:1px solid #517178;padding-top:8px;color:#c8e0e2}}.stats b{{display:block;font-size:30px;color:#95f7d4;font-weight:600}}
summary{{padding:15px 0;font-weight:650;cursor:pointer}}summary:hover{{color:#037765}}details{{border-top:1px solid #dbe6e6}}small{{display:block;font-weight:400;padding-left:1.3em;color:#4c6571;font-size:14px}}
figure{{text-align:center;margin-bottom:22px}}img{{max-width:100%;display:block;margin:auto;border:1px solid #dbe6e6;border-radius:6px}}figcaption,.note{{font-size:14px;color:#526c73;margin:10px 0 0}}
pre{{background:#f3f6f7;padding:16px;white-space:pre-wrap;border-radius:10px;font-size:16px}}.table{{overflow-x:auto}}table{{width:100%;border-collapse:collapse;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;font-size:15px}}th,td{{padding:11px 9px;border-bottom:1px solid #dee8e8}}th:first-child{{text-align:left}}thead{{color:#57727a}}tbody tr:nth-child(n+4){{background:#f5f8f8}}
.line{{display:grid;grid-template-columns:130px 1fr 41px;align-items:center;gap:12px;font-size:14px;margin:13px 0}}.line b{{text-align:right}}.track{{position:relative;height:17px;background:#eff4f6;border-radius:3px}}.bar,i{{position:absolute;height:100%;border-radius:3px}}.c0{{background:#0e8b7d}}.c1{{background:#5373bb}}i{{width:1px;background:#385663}}i.mark{{background:white;width:2px;top:2px;height:13px}}.grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}
@media(max-width:640px){{.stats{{grid-template-columns:1fr 1fr}}.line{{grid-template-columns:80px 1fr 30px;gap:6px;font-size:12px}}.grid{{display:block}}}}
@media print{{body{{background:white}}main{{width:100%}}header{{print-color-adjust:exact}}details,figure,tr{{break-inside:avoid}}}}
</style>
<main>
<header><h4>WINBACK　/　LINUX　　·　　DEBIAN 13</h4>
<h1>后台操作四款软件，前台输入完整保留</h1>
<p>三轮并发实验均通过。每轮使用两个私有 X11 显示会话，前台由程序模拟打字和移动鼠标，所有操作都发生在云端 Linux。</p>
<div class="stats"><div><b>{total}</b>输入字符，含换行</div><div><b>0</b>检测到的失焦事件</div><div><b>0</b>非计划指针移动</div><div><b>3 / 3</b>剪贴板粘贴一致</div></div></header>
<section><h2>移动指针时，后台做了什么</h2>
<p>前台 Mousepad 连续键入 {len(keys("moving"))} 个字符，按计划移动指针 {moves} 次。绿色表示同一桌面上的无焦点操作，蓝色表示另一个显示会话中的操作。</p>
{timeline("moving")}
<p class="note">从第一个字符到最后一个字符共 {data["moving"]["reference"]["foreground"]["elapsed_seconds"]:.1f} 秒。上方竖线表示按键，下方白线表示动作的记录时间。右侧为各时段的按键数，重叠时段会重复计数。条形包含启动或等待时间。</p></section>
<section><h2>窗口截图与保存结果</h2><p>点击下列各行，检查同一轮的真实窗口截图和核验依据。</p>
{detail("Mousepad　·　前台和后台", "前台窗口完全遮住后台编辑器，后台用 AT-SPI 写入中文并保存。", f'<div class="grid">{img("foreground.png", "前台文件首尾的标记来自复制和粘贴检查")}<div><pre>{doc}</pre><p class="note">后台保存的 document.txt 全文。前台文件与预期内容逐字节相同，后台文本未混入其中。</p></div></div>', "open")}
{detail("MATE Calculator　·　37 × 19 = 703", "依次调用六个按钮，逐步读取显示值，再用 OCR 核对最终数字。", img("calculator.png", "计算器没有获得键盘焦点。"))}
{detail("Thunar　·　进入 ORDERS 并新建 batch-2026", f"窗口 OCR 得分 {label["confidence"]:.1f}。双击进入目录，在创建对话框中填写名称，随后检查磁盘。", '<div class="grid">' + img("thunar-before.png", "开始时的 Project 目录") + img("thunar-after.png", "创建后选中的 batch-2026") + "</div>")}
{detail("Inkscape　·　绘制并保存矩形", f"在隔离桌面选择工具、拖动和保存。读取 SVG 验证只有一个矩形，尺寸为 {rect["width"]:.1f} × {rect["height"]:.1f}。", img("inkscape-after.png", "窗口截图来自保存完成后的 Inkscape。"))}
</section>
<section><h2>输入正确性与发送节奏</h2><p>三轮并发和两轮空闲对照都使用真实前台编辑器。对照轮保持其他两个窗口打开，暂停后台任务。最后三列为相邻按键发送间隔，单位为毫秒。</p>
<div class="table"><table><thead><tr><th>实验</th><th>字符</th><th>鼠标移动</th><th>时长</th><th>中位</th><th>95 分位</th><th>最长</th></tr></thead><tbody>{grid()}</tbody></table></div>
<p class="note">95 分位表示约 95% 的间隔不超过该值。模拟器每次主动等待 38 毫秒，还需校验焦点和指针。并发时最长间隔为 {high:.1f} 毫秒。这个指标包含程序本身及系统调度开销，不能换算成物理键盘的响应延迟。样本量不足以推断性能差异的成因。</p></section>
<section><h2>适用范围</h2>
<p><strong>已验证</strong>　两个 Mousepad 进程相互独立，计算器按键可在失去焦点时调用。文件管理器和绘图软件可以在独立的 Xvfb 显示会话中接收键鼠操作。每次记录的 14 个动作前后均有前台按键。</p>
<p><strong>尚未验证</strong>　实际用户桌面、Windows、原生 Wayland、任意第三方应用及长时间负载下的流畅度。没有连接本地电脑。监测依靠 X11 事件与逐键采样，极短变化仍可能漏检。</p>
<p class="note">开发阶段出现过窗口启动焦点超时。调整了控件模式的启动条件和私有显示会话的窗口管理器就绪检查后，按顺序重跑这三轮。报告仅统计修复后的三轮及两轮空闲对照。原始记录和校验脚本随压缩包提供。</p></section></main></html>"""
(root / "report.html").write_text(result, encoding="utf-8")
