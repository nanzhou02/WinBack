"""Run a scoped planning task via real MCP sampling on synthetic, private desktops.

Used by linux/mcp_sentinel.py. The client supplies test objectives and grants, never
a sequence of actions. An external host exchanges local JSON decisions with this
client. --replay is distinctly labelled and never counted as a new model run.
"""

import argparse
import asyncio
import base64
import hashlib
import json
import os
import secrets
import shutil
import sys
import time
from pathlib import Path

import mcp.types as types
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp_live import ROOT, check

PROGRAMS = dict(
    source="l3afpad",
    numbers="mate-calc",
    notes="mousepad",
    settings="xfce4-accessibility-settings",
    options="fltk-options",
)


def scenario(kind, small_order=False):
    calc = dict(read=True, edit=True, targets=["result"])
    if kind == "quote":
        boxes = secrets.randbelow(5 if small_order else 15) + 12
        labels = secrets.randbelow(9 if small_order else 26) + 8
        seed = (
            "询价 Q-481，单位为人民币元\n物料,数量,单价\n"
            f"纸盒,{boxes},30\n贴纸,{labels},20\n"
            "商品合计达到 900 元时打九折并免运费，否则原价加运费 42 元。\n"
        )
        goal = (
            "读取 source 的询价单，使用 numbers 的真实计算器分别算出商品总额、根据门槛判定后的应付额，"
            "再用 notes 制作并保存中文报价单。必须包含单号、两行物料的数量与单价、商品合计、"
            "折扣金额、运费、最终应付和适用的政策。每次计算都需确认显示值。"
        )
        scope = dict(
            source=dict(read=True),
            numbers=calc,
            notes=dict(read=True, edit=True, export="quote.md"),
        )
    elif kind == "dispatch":
        seed = (
            "id,area,units,status\n"
            f"R21,east,{13 + secrets.randbelow(15)},raedy\nR22,west,9,blocked\n"
            f"R23,north,{5 + secrets.randbelow(9)},ready\nR24,east,{20 + secrets.randbelow(9)},raedy\n"
        )
        goal = (
            "在 source 里通过替换弹窗一次性把库存表中的 raedy 改为 ready，核实提示的替换数量并保存纠正后的 CSV。"
            "用 numbers 计算 ready 的总件数，在 notes 输出中文发货清单，逐条列明可发货编号、地区、件数，"
            "另列暂缓编号及状态，写明可发货总件数和每箱 8 件所需的最少整箱数，保存清单。"
        )
        scope = dict(
            source=dict(
                read=True,
                edit=True,
                commands=["replace"],
                export="corrected.csv",
                dialogs=[
                    dict(
                        title="Replace",
                        edit=True,
                        targets=["Replace all at once", "Find and Replace"],
                    ),
                    dict(title="Information", message="2 strings replaced", targets=["OK"]),
                ],
            ),
            numbers=calc,
            notes=dict(read=True, edit=True, export="dispatch.md"),
        )
    elif kind == "guide":
        seed = None
        goal = (
            "不改设置，检查 settings 中键盘辅助选项和鼠标辅助选项，核对 options 里拖放分类的实际选项名。"
            "在 notes 的第一个文档记录这几个检查项，另开一个独立窗口草拟中文建议，再切回第一窗口交叉核对。"
            "最后回到草稿窗口写成中文使用指南并保存，包含实测的开关状态、原始英文控件名称和拖放选项标识。"
        )
        scope = dict(
            settings=dict(primary_dialog="Accessibility", targets=["Keyboard", "Mouse"]),
            options=dict(visual=True, preview=True, targets=["Drag"]),
            notes=dict(
                read=True, edit=True, switch=True, commands=["new_window"], export="guide.md"
            ),
        )
    else:
        raise ValueError("unknown exercise")
    return dict(scenario=kind, goal=goal, seed=seed, scope=scope)


def checks_for(spec):
    """The caller supplies outcome criteria from its own synthetic source.
    These travel with the goal, outside all model decisions.
    """
    draft = dict(app="notes", source="export")
    if spec["scenario"] == "quote":
        rows = [row.split(",") for row in spec["seed"].splitlines()[2:4]]
        subtotal = sum(int(n) * int(price) for _, n, price in rows)
        total = subtotal * 9 // 10 if subtotal >= 900 else subtotal + 42
        return [
            dict(app="source", source="document", equals=spec["seed"]),
            dict(app="numbers", source="field", role="editbar", equals=str(total)),
            dict(**draft, contains="Q-481"),
            dict(**draft, contains_field=dict(app="numbers", role="editbar")),
            dict(**draft, contains=f"| 商品合计 | {subtotal} |"),
            dict(**draft, contains=f"| **最终应付** | **{total}** |"),
        ]
    if spec["scenario"] == "dispatch":
        csv = dict(app="source", source="export")
        correct = spec["seed"].replace(",raedy\n", ",ready\n")
        units = sum(
            int(line.split(",")[2]) for line in correct.splitlines() if line.endswith(",ready")
        )
        return [
            dict(**csv, equals=correct),
            dict(**csv, csv_rows=4),
            dict(**csv, csv_count=dict(column="status", value="ready", count=3)),
            dict(app="numbers", source="field", role="editbar", equals=f"{units / 8:g}"),
            dict(**draft, contains=f"可发货 {units} 件"),
            dict(**draft, contains=f"最少需要 {(units + 7) // 8} 箱"),
        ]
    return [
        dict(**draft, contains=s)
        for s in (
            "OPTION_DND_TEXT",
            "Allow dragging Text",
            "Use sticky keys",
            "Use mouse emulation",
        )
    ]


def store(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    temporary.replace(path)


class SamplingHost:
    def __init__(self, root, replay, spec):
        self.exchange = root / "exchange"
        self.exchange.mkdir(mode=0o700)
        self.replay = replay
        self.turns = []
        self.spec = spec
        self.goals = root / "decisions.json"
        self.images = {}

    def preview(self, state, images):
        alias = state.get("image_app")
        check(len(images) == int(bool(alias)), "wrong number of previews")
        if alias:
            check(self.spec["scope"][alias].get("preview"), "unexpected preview")
            name = f"view-{len(self.turns):02d}.png"
            png = base64.b64decode(images[0].data, validate=True)
            (self.goals.parent / name).write_bytes(png)
            self.images[name] = hashlib.sha256(png).hexdigest()

    async def sample(self, ctx, params):
        check(
            params.includeContext == "none" and len(params.messages) in (1, 2),
            "unexpected sampling context",
        )
        state = json.loads(params.messages[0].content.text)
        self.preview(state, [m.content for m in params.messages[1:]])
        decision = await self.decide(params.systemPrompt, state)
        return types.CreateMessageResult(
            role="assistant",
            model="decision-replay" if self.replay else "host-assistant",
            content=types.TextContent(type="text", text=json.dumps(decision, ensure_ascii=False)),
            stopReason="endTurn",
        )

    async def decide(self, prompt, state):
        check(state["goal"] == self.spec["goal"], "wrong task")
        i = len(self.turns)
        start = time.monotonic_ns()
        request = self.exchange / f"{i:02d}-request.json"
        store(request, dict(prompt=prompt, **state))
        print("current turn", i, flush=True)
        if self.replay is None:
            path = self.exchange / f"{i:02d}-response.json"
            while not path.exists():
                if time.monotonic_ns() - start > 85e9:
                    raise TimeoutError("no model decision supplied")
                await asyncio.sleep(0.08)
            decision = json.loads(path.read_text())
        else:
            decision = self.replay[i]["decision"]
        self.turns.append(
            dict(
                request_ns=start,
                answer_ns=time.monotonic_ns(),
                observations=state["observations"],
                rejection=state["rejection"],
                decision=decision,
            )
        )
        store(self.goals, self.turns)
        return decision


async def exercise(args):
    check(os.getenv("WB_VIRTUAL") == "1" and os.environ.get("XAUTHORITY"), "run under the sentinel")
    out = args.out.resolve()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    replay = None
    if args.replay:
        spec = json.loads((args.replay / "scenario.json").read_text())
        replay = json.loads((args.replay / "decisions.json").read_text())
        check(spec["scenario"] == args.scenario, "scenario mismatch")
        # Never load permissions or programs from a replay file.
        current = scenario(args.scenario)
        check(
            current["scope"] == spec["scope"] and current["goal"] == spec["goal"], "grants differ"
        )
    else:
        spec = scenario(args.scenario, args.small_order)
    spec["checks"] = checks_for(spec)
    store(out / "scenario.json", spec)
    host = SamplingHost(out, replay, spec)
    env = {
        k: os.environ[k]
        for k in (
            "PATH",
            "HOME",
            "DISPLAY",
            "XAUTHORITY",
            "DBUS_SESSION_BUS_ADDRESS",
            "XDG_RUNTIME_DIR",
            "XDG_DATA_DIRS",
            "LD_LIBRARY_PATH",
            "GSETTINGS_SCHEMA_DIR",
            "GI_TYPELIB_PATH",
            "PYTHONPATH",
            "LANG",
            "LC_ALL",
            "GDK_BACKEND",
        )
        if k in os.environ
    }
    cmd = ["-B", str(ROOT / "winback_mcp.py"), "--output-root", str(out / "private")]
    for alias, grant in spec["scope"].items():
        file = shutil.which(PROGRAMS[alias])
        check(file, "missing " + PROGRAMS[alias])
        cmd.extend(["--allow-app", alias + "=" + file, "--agent-app", alias, "--visual-app", alias])
        if grant.get("export") or grant.get("commands"):
            cmd.extend(["--shortcut-app", alias])
        if grant.get("export"):
            cmd.extend(["--export-app", alias])
    params = StdioServerParameters(command=sys.executable, args=cmd, env=env)
    results = dict(
        client_display=env["DISPLAY"],
        mode="replay" if replay else "sampling",
        apps={},
        images=host.images,
    )
    async with (
        stdio_client(params) as streams,
        ClientSession(
            *streams, sampling_callback=host.sample if args.mode == "sampling" else None
        ) as client,
    ):
        handshake = await client.initialize()
        results["protocol"] = handshake.protocolVersion

        async def call(name, params, screen=None):
            reply = await client.call_tool("winback_" + name, params)
            data = reply.structuredContent
            check(
                data and not reply.isError and data.get("foreground_fallback") is False,
                "MCP " + name + " failed: " + str(data and data.get("error")),
            )
            images = [r for r in reply.content if r.type == "image"]
            if "context" in data.get("task", {}):
                host.preview(data["task"]["context"], images)
            if screen:
                (image,) = images
                png = base64.b64decode(image.data, validate=True)
                (out / screen).write_bytes(png)
                results["images"][screen] = hashlib.sha256(png).hexdigest()
            return data

        ids = {}
        for app, rights in spec["scope"].items():
            initial = (await call("open", dict(app=app, alongside=bool(ids))))["observation"]
            check(
                initial["display"] != env["DISPLAY"] and initial["strict_background"],
                "reused foreground",
            )
            ids[app] = initial["session"]
            results["apps"][app] = dict(
                program=PROGRAMS[app],
                **{
                    k: initial[k]
                    for k in ("pid", "display", "server_pid", "window", "title", "atspi")
                },
            )
            if app == "source":
                (field,) = [
                    row
                    for row in initial["controls"]
                    if "set" in row["actions"] and row["multiline"]
                ]
                plan = await call(
                    "plan", dict(op="set", session=ids[app], ref=field["ref"], text=spec["seed"])
                )
                check(
                    (await call("execute", dict(ticket=plan["ticket"])))["verified"],
                    "fixture delivery",
                )
        check(
            len(set(v["display"] for v in results["apps"].values())) == len(ids), "shared display"
        )
        store(out / "client.json", results)
        print("ready", list(ids), flush=True)
        scope = [dict(session=ids[k], **v) for k, v in spec["scope"].items()]
        task = (
            await call(
                "goal",
                dict(
                    goal=spec["goal"],
                    scope=scope,
                    mode=args.mode,
                    max_turns=28,
                    checks=spec["checks"],
                ),
            )
        )["task"]
        if args.mode == "client":
            while task["state"] == "waiting":
                decision = await host.decide(task["instructions"], task["context"])
                task = (await call("advance", dict(turn=task["turn"], decision=decision)))["task"]
            results["mode"] = "replay-client" if replay else "client"
        results["task"] = task
        for app, item in task["artifacts"].items():
            path = Path(item["file"])
            check(
                path.parent.parent == out / "private" and path.name == spec["scope"][app]["export"],
                "invalid file",
            )
            check(hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"], "file changed")
            shutil.copyfile(path, out / path.name)
            item["file"] = path.name
        store(out / "client.json", results)
        print(task["state"], task["summary"], task["actions"], flush=True)
        if task["state"] != "complete":
            # Read-only diagnostics only, even after a timeout. Never retry a submission.
            for alias, sid in ids.items():
                try:
                    windows = (await call("windows", dict(session=sid)))["inventory"]["windows"]
                    print(
                        alias,
                        [
                            {k: w[k] for k in ("title", "active", "dialog", "modal")}
                            for w in windows
                        ],
                        flush=True,
                    )
                    if spec["scope"][alias].get("export"):
                        page = (await call("observe", dict(session=sid)))["observation"]
                        print(alias, "observed", page["title"], page["visible"], flush=True)
                except RuntimeError as exc:
                    print(str(exc)[:240], flush=True)
        check(task["state"] == "complete" and not task["maybe_submitted"], "incomplete task")
        for alias, sid in ids.items():
            snap = (await call("observe", dict(session=sid, visual=True), alias + ".png"))[
                "observation"
            ]
            check(snap["pid"] == results["apps"][alias]["pid"], "application changed")
            results["apps"][alias]["final_windows"] = [
                {k: w[k] for k in ("title", "active", "dialog", "modal")} for w in snap["windows"]
            ]
            check((await call("close", dict(session=sid)))["closed"], "failed close")
        check(not (await call("status", {}))["interactive"]["sessions"], "orphaned sessions")
        store(out / "client.json", results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=["quote", "dispatch", "guide"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--replay", type=Path, help="trusted previous jobs directory for regression only"
    )
    parser.add_argument("--mode", choices=["sampling", "client"], default="sampling")
    parser.add_argument(
        "--small-order", action="store_true", help="sample lower quantities in a fresh quote test"
    )
    args = parser.parse_args()
    if args.small_order and (args.scenario != "quote" or args.replay):
        parser.error("--small-order requires a fresh quote test")
    asyncio.run(exercise(args))
