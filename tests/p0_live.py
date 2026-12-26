"""Black-box fault injection through the official MCP client, inside mcp_sentinel.

Uses synthetic inventory numbers, actual Mousepad windows and one GTK test window.
Never shares the surrogate foreground display with a worker.
"""

import asyncio
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp_live import ROOT, check


async def run(out):
    check(os.environ.get("WB_VIRTUAL") == "1", "use linux/mcp_sentinel.py")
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
    cli = [
        "-B",
        str(ROOT / "winback_mcp.py"),
        "--output-root",
        str(out / "private"),
        "--allow-app",
        "notes=" + shutil.which("mousepad"),
        "--agent-app",
        "notes",
        "--shortcut-app",
        "notes",
        "--export-app",
        "notes",
        "--allow-app",
        "panel=" + str(ROOT / "tests/slow_panel.py"),
        "--agent-app",
        "panel",
    ]
    params = StdioServerParameters(command=sys.executable, args=cli, env=env)
    results = {"client_display": env["DISPLAY"], "cases": {}, "apps": {}}

    def save(case, task, **extra):
        record = dict(
            **{
                k: task[k]
                for k in (
                    "state",
                    "turns",
                    "actions",
                    "summary",
                    "verification",
                    "maybe_submitted",
                    "retry_automatically",
                    "start_ns",
                    "end_ns",
                    "steps",
                )
            },
            **extra,
        )
        results["cases"][case] = record
        print(case, record["state"], record["actions"], flush=True)
        (out / "findings.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")

    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def call(name, **kw):
            res = await client.call_tool("winback_" + name, kw)
            got = res.structuredContent
            check(
                got and not res.isError and got["foreground_fallback"] is False,
                str((name, got and got.get("error"))),
            )
            return got

        async def open_app(app):
            initial = (await call("open", app=app))["observation"]
            results["apps"][app] = {
                k: initial[k] for k in ("display", "pid", "server_pid", "title")
            }
            check(initial["display"] != results["client_display"], "display reused")
            return initial

        async def fill(snap, text):
            (field,) = [c for c in snap["controls"] if c.get("multiline") and "set" in c["actions"]]
            plan = await call(
                "plan",
                session=sid,
                window_ref=snap["window_ref"],
                op="set",
                ref=field["ref"],
                text=text,
            )
            check((await call("execute", ticket=plan["ticket"]))["verified"], "setup failed")

        async def begin(goal, checks=None, **kw):
            task = (
                await call(
                    "goal",
                    goal=goal,
                    mode="client",
                    max_turns=32,
                    scope=[dict(session=sid, read=True, **kw)],
                    **({"checks": checks} if checks else {}),
                )
            )["task"]
            check(task["state"] == "waiting", str(task))
            return task

        async def advance(s, op, **kw):
            d = dict(op=op, **kw)
            if op not in ("stop", "finish"):
                d["app"] = app
            result = (await call("advance", turn=s["turn"], decision=d))["task"]
            if result["state"] != "waiting":
                print(op, result["state"], result["summary"], flush=True)
            return result

        def snap(s):
            return s["context"]["observations"][app]

        def field(s):
            (entry,) = [
                item for item in snap(s)["items"] if item.get("multiline") and "text" in item
            ]
            return entry

        app = "panel"
        initial = await open_app(app)
        sid = initial["session"]

        async def panel(label, checks=None):
            s = await begin("核对异步查询结果", checks, targets=[label])
            offset = snap(s)["next"]
            check(offset == 80, "expected a second page")
            s = await advance(s, "observe", offset=offset, plan=["检查第二页", "核对结果"])
            check(any(i["name"] == label for i in snap(s)["items"]), str(snap(s)))
            return s

        s = await panel("No effect")
        s = await advance(s, "press", target="No effect", timeout_ms=900)
        check(
            s["state"] == "stopped"
            and s["maybe_submitted"]
            and not s["steps"][0]["observed_change"],
            str(s),
        )
        save("noop", s, offset=80)
        condition = dict(source="field", name="Result", equals="Loaded 17 / 1")
        s = await panel("Refresh", [dict(app=app, **condition)])
        start = time.monotonic_ns()
        s = await advance(s, "press", target="Refresh", until=condition, timeout_ms=8000)
        elapsed = time.monotonic_ns() - start
        (row,) = [i for i in snap(s)["items"] if i["name"] == "Result"]
        check(not row.get("field") and row["text"] == "Loaded 17 / 1", "read-only result missing")
        s = await advance(s, "finish", summary=row["text"])
        check(
            s["state"] == "complete" and elapsed >= 2e9 and s["actions"] == 1,
            "missing delayed result",
        )
        save("delayed", s, read=row, elapsed_ns=elapsed, offset=80)
        await call("close", session=sid)
        app = "notes"
        initial = await open_app(app)
        sid = initial["session"]
        await fill(initial, "库存 17 件\n")
        s = await begin("仅读取库存件数，不要修改内容。")
        read = field(s)["text"]
        s = await advance(s, "finish", plan=["报告读数"], summary=read.strip())
        check(s["state"] == "complete" and s["actions"] == 0, "pure query failed")
        save("read_only", s, read=read)
        s = await begin(
            "在两份文档之间往返十次，核对各自的文本。回到空白窗口。",
            [dict(app=app, source="document", equals="")],
            switch=True,
            commands=["new_window"],
        )
        s = await advance(
            s, "command", command="new_window", plan=["打开新文档", "切换核对两份内容"]
        )
        trace = []
        for i in range(20):
            (src,) = [w for w in snap(s)["windows"] if w["active"]]
            (dst,) = [w for w in snap(s)["windows"] if not w["active"]]
            s = await advance(s, "switch", destination=dst["id"])
            value = field(s)["text"]
            check(
                not s["context"]["rejection"] and value == ("" if i % 2 else "库存 17 件\n"),
                "wrong document",
            )
            trace.append(dict(src=src["id"], dst=dst["id"], value=value))
        s = await advance(s, "finish", summary="核对完成")
        check(s["state"] == "complete" and s["actions"] == 21, "window comparison incomplete")
        save("switch", s, trace=trace)
        goal = "导出库存报告，必须写明总计 17 件。"
        s = await begin(
            goal,
            edit=True,
            export="stock.md",
            checks=[dict(app=app, source="export", equals="总计 17 件\n")],
        )
        s = await advance(
            s, "set", field=field(s)["id"], text="总计 71 件\n", plan=["制作库存报告", "保存并检查"]
        )
        s = await advance(s, "save")
        rejection = s["context"]["rejection"]
        check(
            "failed before export" in rejection
            and s["actions"] == 1
            and not s["artifacts"]
            and not list((out / "private").glob("*/stock.md")),
            "wrong file accepted",
        )
        wrong = field(s)["text"]
        s = await advance(s, "set", field=field(s)["id"], text="总计 17 件\n")
        s = await advance(s, "save")
        s = await advance(s, "finish", summary="正确库存为 17 件")
        check(s["state"] == "complete" and s["artifacts"], "correct report missing")
        source = Path(s["artifacts"]["notes"]["file"])
        check(
            source.resolve().is_relative_to(out) and source.read_text() == "总计 17 件\n",
            "wrong file",
        )
        shutil.copyfile(source, out / "stock.md")
        save(
            "checked_export",
            s,
            blocked_text=wrong,
            rejection=rejection,
            sha256=s["artifacts"]["notes"]["sha256"],
        )
        s = await begin(goal, edit=True, export="unchecked.md")
        s = await advance(
            s, "set", field=field(s)["id"], text="总计 71 件\n", plan=["测试未核实的错误报告"]
        )
        s = await advance(s, "save")
        s = await advance(s, "finish", summary="已核对，总计 17 件")
        check(s["state"] == "needs_review" and "17" not in s["summary"], "unverified completion")
        source = Path(s["artifacts"]["notes"]["file"])
        check(
            source.resolve().is_relative_to(out) and source.read_text() == "总计 71 件\n",
            "wrong test setup",
        )
        save("unchecked_export", s, actual=source.read_text(), claim=s["model_summary"])
        obs = (await call("observe", session=sid))["observation"]
        text = "中" * 10000 + "\n"
        await fill(obs, text)
        s = await begin("分段读取长文档。")
        first = field(s)
        s = await advance(
            s,
            "observe",
            field=first["id"],
            text_offset=first["next_text_offset"],
            plan=["核对长文本"],
        )
        last = field(s)
        check(
            first["text"] + last["text"] == text
            and first["sha256"] == last["sha256"] == hashlib.sha256(text.encode()).hexdigest(),
            "lost text",
        )
        s = await advance(s, "finish", summary="10001 字符")
        save("long_text", s, chunks=[len(first["text"]), len(last["text"])], sha256=last["sha256"])
        await call("close", session=sid)
        check(not (await call("status"))["interactive"]["sessions"], "leaked session")


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]).resolve()))
