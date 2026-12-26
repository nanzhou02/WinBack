"""End-to-end client of the public interactive tools. Run via linux/mcp_sentinel.py."""

import argparse
import asyncio
import base64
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

# These expectations live only in the test client. The server receives opaque aliases.
APPS = {
    "editor": "l3afpad",
    "search": "xfce4-settings-manager",
    "icons": "gtk3-icon-browser",
    "tabs": "xfce4-accessibility-settings",
    "options": "fltk-options",
}
VISUAL = {"options", "tabs", "icons", "search"}


class Client:
    def __init__(self, connection, dest):
        self.connection = connection
        self.dest = dest
        self.report = dict(client_display=os.environ["DISPLAY"], jobs=[], checks=[])
        self.session = None
        self.job = None

    async def call(self, tool, reject=None, picture=None, **args):
        reply = await self.connection.call_tool("winback_" + tool, args)
        data = reply.structuredContent
        check(data and data.get("foreground_fallback") is False, "missing policy")
        if reject:
            check(
                reply.isError and not data["ok"] and not data["retry_automatically"],
                "unexpected acceptance: " + reject,
            )
            self.report["checks"].append(reject)
            return
        check(not reply.isError and data["ok"], tool + " failed: " + str(data.get("error")))
        if picture:
            (png,) = [x for x in reply.content if x.type == "image"]
            buf = base64.b64decode(png.data, validate=True)
            check(png.mimeType == "image/png" and buf.startswith(b"\x89PNG"), "preview")
            (self.dest / picture).write_bytes(buf)
            self.job["images"][picture] = hashlib.sha256(buf).hexdigest()
        return data

    def bound(self, obj):
        check(obj["strict_background"] and not obj["foreground_fallback"], "policy")
        check(obj["session"] == self.session, "session changed")
        for k in ("app", "display", "pid", "server_pid", "window"):
            check(self.job[k] == obj[k], "wrong live target: " + k)

    async def open(self, alias):
        start = time.monotonic_ns()
        obj = (await self.call("open", app=alias))["observation"]
        self.session = obj["session"]
        self.job = {
            k: obj[k]
            for k in ("app", "display", "pid", "server_pid", "window", "atspi", "title", "visible")
        }
        self.job.update(program=APPS[alias], start_ns=start, steps=[], images={}, observations=[])
        self.bound(obj)
        check(
            alias == obj["app"] and obj["display"] != self.report["client_display"],
            "shared display",
        )
        self.report["jobs"].append(self.job)
        print("opened", APPS[alias], obj["visible"], flush=True)
        return obj

    async def observe(self, picture=None):
        await asyncio.sleep(0.32)
        obj = (
            await self.call("observe", session=self.session, visual=bool(picture), picture=picture)
        )["observation"]
        self.bound(obj)
        return obj

    async def read(self, ref, expected):
        obj = (await self.call("observe", session=self.session, ref=ref))["observation"]
        check(
            obj["verified"] and not obj["submitted"] and obj["text"] == expected,
            "inexact text readback",
        )
        self.job["observations"].append(dict(text=obj["text"], time_ns=time.monotonic_ns()))

    async def act(self, operation, route="AT-SPI", **intent):
        start = time.monotonic_ns()
        plan = await self.call("plan", session=self.session, op=operation, **intent)
        self.bound(plan["plan"])
        check(not plan["submitted"] and plan["plan"]["route"] == route, "wrong method")
        execution = time.monotonic_ns()
        reply = await self.call("execute", ticket=plan["ticket"])
        end = time.monotonic_ns()
        result = reply["result"]
        self.bound(result)
        check(
            reply["submitted"] and result["route"] == route and result["op"] == operation,
            "dispatch",
        )
        check(result["action"] == plan["plan"]["action"], "planned action changed")
        check(reply["verified"] == (route == "AT-SPI"), "incorrect verification claim")
        record = dict(
            start_ns=start,
            execution_ns=execution,
            end_ns=end,
            time_ns=result["time_ns"],
            route=route,
            op=operation,
            action=result["action"],
            verified=reply["verified"],
        )
        for key in ("target", "control", "characters", "box", "confidence", "start"):
            if key in plan["plan"]:
                record[key] = plan["plan"][key]
        if "evidence" in result:
            record["evidence"] = result["evidence"]
        self.job["steps"].append(record)
        print("submitted", operation, route, flush=True)
        return plan["ticket"]

    def confirm(self, name, condition):
        check(condition, name + " not confirmed")
        self.job["observations"].append(dict(found=name, time_ns=time.monotonic_ns()))

    async def close(self):
        check((await self.call("close", session=self.session))["closed"], "close")
        self.job["end_ns"] = time.monotonic_ns()
        print("verified and closed", self.job["program"], flush=True)


def one(snapshot, action, name=None):
    matches = [
        c
        for c in snapshot["controls"]
        if action in c["actions"] and (name is None or c["name"] == name)
    ]
    check(len(matches) == 1, "expected one " + action + " " + str(name))
    return matches[0]


async def run(c):
    status = await c.call("status")
    check(set(status["interactive"]["allowed"]) == set(APPS), "owner grants")
    await c.call("open", "unregistered executable", app="/bin/sh")
    await c.call("open", "caller display", app="editor", display=os.environ["DISPLAY"])
    await c.call("open", "diagnostic alias", app="inspect-only")

    initial = await c.open("editor")
    await c.call("open", "second live target", app="tabs")
    await c.call("observe", "unauthorized preview", session=c.session, visual=True)
    ref = one(initial, "set")["ref"]
    await c.call(
        "plan",
        "foreground override",
        session=c.session,
        op="set",
        ref=ref,
        text="x",
        foreground=True,
    )
    for n, text in enumerate(("WinBack 7319\n第一行", "WinBack 7319\n第一行\nsecond edit")):
        ticket = await c.act("set", ref=ref, text=text)
        if not n:
            await c.call("execute", "spent ticket", ticket=ticket)
            await c.call("observe", "stale control", session=c.session, ref=ref)
        ref = one(await c.observe(), "set")["ref"]
        await c.read(ref, text)
    await c.close()
    await c.call("observe", "closed session", session=c.session)

    initial = await c.open("search")
    await c.call("plan", "disabled button", session=c.session, op="click", target="All Settings")
    await c.call("plan", "foreign control", session=c.session, op="set", ref=ref, text="x")
    field = one(initial, "set")
    await c.act("set", target=field["name"], text="Keyboard")
    searched = await c.observe("search.png")
    await c.read(one(searched, "set")["ref"], "Keyboard")
    await c.act("set", ref=one(searched, "set")["ref"], text="")
    await c.read(one(await c.observe(), "set")["ref"], "")
    await c.close()

    initial = await c.open("icons")
    symbol = one(initial, "select", "Symbolic")
    check(not symbol["selected"], "radio initial condition")
    await c.act("click", ref=symbol["ref"])
    selected = await c.observe("icons.png")
    c.confirm("Symbolic", one(selected, "select", "Symbolic")["selected"])
    await c.call("plan", "already selected", session=c.session, op="select", target="Symbolic")
    await c.act("select", target="Normal")
    c.confirm("Normal", one(await c.observe(), "select", "Normal")["selected"])
    await c.close()

    initial = await c.open("tabs")
    await c.call(
        "plan", "duplicate label", session=c.session, op="click", target="Start With Session"
    )
    await c.act("click", target=one(initial, "select", "Keyboard")["name"])
    keys = await c.observe("keyboard.png")
    c.confirm("Sticky Keys", any(e["name"] == "Sticky Keys" for e in keys["controls"]))
    await c.act("select", ref=one(keys, "select", "Mouse")["ref"])
    c.confirm("Mouse", one(await c.observe(), "select", "Mouse")["selected"])
    await c.close()

    initial = await c.open("options")
    check(not initial["atspi"], "expected visual-only window")
    await c.call("plan", "duplicate OCR", session=c.session, op="click", target="Options")
    before = await c.observe("options-before.png")
    check(before.get("frame") and before["ocr"], "no stable preview")
    (print_hit,) = [h for h in before["ocr"] if h["word"] == "Print" and h["confidence"] >= 75]
    x, y, w, h = print_hit["box"]
    await c.call(
        "plan",
        "outside window",
        session=c.session,
        op="point",
        frame=before["frame"],
        start=[4000, 4000],
    )
    await c.act("point", "XTEST", frame=before["frame"], start=[x + w // 2, y + h // 2])
    await c.call(
        "plan", "stale frame", session=c.session, op="point", frame=before["frame"], start=[x, y]
    )
    printed = await c.observe("options-print.png")
    names = [item["word"] for item in printed["ocr"]]
    c.confirm("PRINTER", any("PRINTER" in name for name in names))
    await c.act("click", "OCR + XTEST", target="Drag")
    after = await c.observe("options-drag.png")
    c.confirm("OPTION_DND_TEXT", any(word["word"] == "OPTION_DND_TEXT" for word in after["ocr"]))
    await c.close()


async def main(out):
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    check(
        os.getenv("WB_VIRTUAL") == "1" and os.environ.get("XAUTHORITY"), "run via mcp_sentinel.py"
    )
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
    args = [
        "-B",
        str(ROOT / "winback_mcp.py"),
        "--output-root",
        str(out.resolve()),
        "--probe-app",
        "inspect-only=" + str(shutil.which("l3afpad")),
    ]
    for alias, name in APPS.items():
        binary = shutil.which(name)
        check(binary, "missing " + name)
        args.extend(["--allow-app", alias + "=" + binary])
        if alias in VISUAL:
            args.extend(["--visual-app", alias])
    params = StdioServerParameters(command=sys.executable, args=args, env=env)
    async with stdio_client(params) as streams, ClientSession(*streams) as connection:
        await connection.initialize()
        tools = {item.name for item in (await connection.list_tools()).tools}
        check(
            {"winback_open", "winback_plan", "winback_execute", "winback_close", "winback_observe"}
            <= tools,
            "missing tools",
        )
        client = Client(connection, out)
        await run(client)
        (out / "client.json").write_text(
            json.dumps(client.report, ensure_ascii=False, indent=2) + "\n"
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", required=True, type=Path)
    asyncio.run(main(cli.parse_args().out))
