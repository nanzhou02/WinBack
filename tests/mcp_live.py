"""Exercise the production server through the official stdio client on Linux."""

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from xml.etree import ElementTree

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
CASES = [
    ("mousepad", dict(op="write", text="WinBack MCP\n后台测试 7319\n"), "AT-SPI"),
    ("mate-calc", dict(op="multiply", a=37, b=19), "AT-SPI"),
    ("thunar", dict(op="folder", name="mcp-7319"), "OCR + XTEST"),
    ("inkscape", dict(op="rectangle", end=[0.60, 0.63]), "XTEST"),
]


def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def isolated(observation):
    check(observation["display"] != os.environ["DISPLAY"], "inherited desktop reused")
    check(
        observation["strict_background"] and not observation["foreground_fallback"], "unsafe policy"
    )
    check(observation["server_pid"] > 0, "missing display identity")


def output_check(out, app, job, result):
    folder = Path(result["output"])
    check(folder.parent == out and result["steps"], "unexpected output or steps")
    if app == "mousepad":
        check((folder / "document.txt").read_bytes() == job["text"].encode(), "background text")
    elif app == "mate-calc":
        check(result["result"] == "703" and result["ocr_confirmed"], "calculator or OCR")
    elif app == "thunar":
        check((folder / "Project/ORDERS" / job["name"]).is_dir(), "folder not created")
    else:
        rects = ElementTree.parse(folder / "drawing.svg").findall(
            ".//{http://www.w3.org/2000/svg}rect"
        )
        check(
            len(rects) == 1 and min(float(rects[0].get(k)) for k in ("width", "height")) > 25,
            "missing rectangle",
        )


async def test(out, extra):
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    out = out.resolve()
    # Deliberately pass the monitored desktop to the server, never point a worker at it.
    env = {
        key: os.environ[key]
        for key in (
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
        if key in os.environ
    }
    check(
        all(env.get(k) for k in ("DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS")),
        "run via mcp_sentinel.py",
    )
    args = ["-B", str(ROOT / "winback_mcp.py"), "--output-root", str(out)]
    if extra:
        args.extend(["--probe-app", "extra=" + str(extra.resolve())])
    params = StdioServerParameters(command=sys.executable, args=args, env=env)
    results = {"client_display": env["DISPLAY"], "jobs": [], "checks": []}
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        handshake = await client.initialize()
        results["protocol"] = handshake.protocolVersion
        results["tools"] = [t.name for t in (await client.list_tools()).tools]
        check(
            set(results["tools"])
            == {"winback_" + k for k in ("status", "probe", "plan", "execute", "cancel")},
            "tool list",
        )

        async def call(tool, arguments, fail=False):
            r = await client.call_tool("winback_" + tool, arguments)
            payload = r.structuredContent
            check(
                r.isError == fail and payload and payload["ok"] == (not fail),
                f"unexpected {tool} result: {payload.get('error') if payload else 'not structured'}",
            )
            check(payload.get("foreground_fallback") is False, "unsafe fallback flag")
            return payload

        status = await call("status", {})
        check(status["platform"] == "linux", "wrong backend")
        for name, tool, params in [
            ("foreground override", "plan", {"op": "multiply", "a": 3, "b": 7, "foreground": True}),
            ("unauthorized program", "probe", {"app": "/bin/sh"}),
            ("caller-selected display", "probe", {"app": "mousepad", "display": env["DISPLAY"]}),
            ("path traversal", "plan", {"op": "folder", "name": "../escape"}),
            ("unissued ticket", "execute", {"ticket": "A" * 32}),
        ]:
            await call(tool, params, True)
            results["checks"].append(name)
        probe = (await call("probe", dict(app="mousepad", label="Save")))["probe"]
        isolated(probe)
        check(
            probe["recommendation"]["route"] == "STOP" and not probe["steps"],
            "disabled Save accepted",
        )
        results["checks"].append("disabled Save refused")
        if extra:
            probe = (await call("probe", dict(app="extra")))["probe"]
            isolated(probe)
            check(not probe["steps"] and probe["read_only"], "custom probe wrote to application")
            results["extra"] = {
                k: probe[k] for k in ("app", "display", "pid", "title", "intent", "recommendation")
            }
        for app, job, expected in CASES:
            start = time.monotonic_ns()
            plan = await call("plan", job)
            probe = plan["plan"]["probe"]
            isolated(probe)
            check(
                probe["app"] == app and probe["read_only"] and not probe["steps"],
                "unexpected probe action",
            )
            check(plan["plan"]["route"] == expected and not plan["submitted"], "wrong method")
            token = {"ticket": plan["ticket"]}
            begin = time.monotonic_ns()
            answer = await call("execute", token)
            end = time.monotonic_ns()
            result = answer["result"]
            isolated(result)
            check(
                answer["verified"] and result["server_pid"] != probe["server_pid"],
                "no fresh instance",
            )
            check(result["steps"][0]["route"] == expected, "execution route changed")
            output_check(out, app, job, result)
            await call("execute", token, True)
            results["checks"].append("spent ticket " + app)
            results["jobs"].append(
                dict(
                    app=app,
                    start_ns=start,
                    execution_ns=begin,
                    end_ns=end,
                    display=result["display"],
                    server_pid=result["server_pid"],
                    pid=result["pid"],
                    controls=probe["atspi"]["visited"],
                    tree=probe["atspi"]["status"],
                    route=expected,
                    steps=result["steps"],
                    verified=True,
                )
            )
            print(app, expected, len(result["steps"]), "PASS", flush=True)
        plan = await call("plan", dict(op="multiply", a=6, b=7))
        ticket = {"ticket": plan["ticket"]}
        check((await call("cancel", ticket))["cancelled"], "not cancelled")
        await call("execute", ticket, True)
        results["checks"].append("cancelled ticket")
    (out / "client.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument(
        "--extra", type=Path, help="optional trusted GUI executable for a read-only probe"
    )
    args = cli.parse_args()
    asyncio.run(test(args.out, args.extra))
