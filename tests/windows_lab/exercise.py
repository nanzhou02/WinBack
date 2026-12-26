"""Run the production broker in an isolated, logged-in Windows runner."""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bridge.native import Refused, Windows


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def inventory(live, view):
    controls = list(view["controls"])
    while view["next_offset"] is not None:
        view = live.observe(view["session"], offset=view["next_offset"])
        controls.extend(view["controls"])
    return controls


def exercise(app, slot, pid, result):
    broker = Windows(grants={app: slot})
    live = broker.live
    probe = broker.probe(app=app)
    require(probe["foreground"]["allowed"] and probe["session"] == "main", "wrong desktop")
    result["can_act"] = probe["canAct"]
    view = live.open(app)
    require(view["pid"] == pid and not view["foreground_fallback"], "wrong target")
    sid = view["session"]
    controls = inventory(live, view)
    if app.startswith("chrome"):
        for _ in range(4):
            if any(c["name"] == "WB entry" and "read" in c["actions"] for c in controls):
                break
            time.sleep(0.6)
            controls = inventory(live, live.observe(sid))
    result["controls"] = len(controls)
    result["roles"] = dict(Counter(c["role"] for c in controls))
    result["actions"] = dict(Counter(a for c in controls for a in c["actions"]))
    result["dialog"] = any(w["dialog"] for w in view["windows"])

    def act(op, control, **args):
        result["stage"] = "plan-" + op
        plan, binding = broker.prepare(dict(session=sid, op=op, ref=control["ref"], **args))
        route = "win32-edit" if app == "notepad" else "uia"
        require(plan["route"] == route and not plan["submitted"], "unexpected route")
        result["route"] = route
        result["stage"] = "execute-" + op
        out = broker.execute(binding)
        require(out["submitted"] and (op == "click" or out["verified"]), "no readback")
        require(out["result"]["provider"] == plan["provider"], "dispatch provider changed")
        result.setdefault("providers", []).append(plan["provider"])
        result.setdefault("submissions", []).append(op)

    if app in ("word", "excel", "powerpoint", "wechat"):
        # Only return aggregate capabilities, never login text, QR codes or images.
        expected = {
            "Sign in",
            "Activate Office",
            "Accept",
            "Close",
            "Get started",
            "Skip for now",
            "Scan QR Code",
            "Log In",
            "Switch Account",
            "Settings",
            "Language",
            "View",
            "Home",
            "File",
            "A1",
            "Slide 1",
            "Zoom In",
            "Zoom Out",
            "Viewer Mode",
            "Zoom",
            "登录",
            "设置",
            "切换账号",
            "微信",
            "Weixin",
            "WeChat",
        }
        result["labels"] = sorted({c["name"] for c in controls} & expected)
        result["viewer_banner"] = any("viewer mode" in c["name"].lower() for c in controls)
        result["fixture_title"] = "winback" in view["title"].lower()
        if app == "wechat":
            result["buttons"] = [
                c["name"]
                for c in controls
                if c["role"] == "button" and re.fullmatch(r"[A-Za-z .-]{1,38}", c["name"])
            ]
        if app == "wechat":
            require(not result["dialog"] and "Weixin" in result["labels"], "unexpected login page")
            hits = [
                c
                for c in controls
                if c["name"] == "Transfer files only" and "click" in c["actions"]
            ]
            require(len(hits) == 1, "no unambiguous pre-login mode switch")
            act("click", hits[0])
            time.sleep(1.2)
            after = inventory(live, live.observe(sid))
            result["after_buttons"] = [
                c["name"]
                for c in after
                if c["role"] == "button" and re.fullmatch(r"[A-Za-z .-]{1,38}", c["name"])
            ]
            result["after_controls"] = len(after)
            result["mode_label_changed"] = {
                c["name"] for c in after if c["role"] == "label" and "transfer" in c["name"].lower()
            } != {
                c["name"] for c in controls if c["role"] == "label" and "transfer" in c["name"].lower()
            }
            result["visible_text_changed"] = {
                (c["role"], c["name"]) for c in after
            } != {(c["role"], c["name"]) for c in controls}
        else:
            found = any("WB-Office-17" in c["name"] for c in controls)
            for c in controls:
                if not found and c["role"] == "document" and "read" in c["actions"]:
                    found = "WB-Office-17" in live.observe(sid, c["ref"])["text"]
            result["document_marker"] = found
            tabs = [
                c
                for c in controls
                if c["role"] == "page tab"
                and c["name"] == "View"
                and "select" in c["actions"]
                and not c.get("selected")
            ]
            if not result["dialog"] and result["fixture_title"] and len(tabs) == 1:
                act("select", tabs[0])
                after = inventory(live, live.observe(sid))
                result["view_selected"] = any(
                    c["name"] == "View" and c.get("selected") for c in after
                )
        result["outcome"] = "observed" if controls else "no-controls"
        return

    def match(rows, op, name=None, automation_id=None):
        hits = [
            c
            for c in rows
            if op in c["actions"]
            and (name is None or c["name"] == name)
            and (automation_id is None or c["automation_id"] == automation_id)
        ]
        require(len(hits) == 1, f"{op} candidates={len(hits)}")
        return hits[0]

    entry, button, expected = {}, {}, None
    if app == "demo":
        entry, button = {"automation_id": "Query"}, {"automation_id": "Search"}
        content, expected = "WB-001", "已找到 WB-001"
    elif app.startswith("chrome"):
        entry, button = {"name": "WB entry"}, {"name": "WB apply"}
        content, expected = "WB-17-中文", "Confirmed WB-17-中文"
        result["page"] = {
            x: sum(c["name"] == x for c in controls) for x in ["WB entry", "WB apply", "Waiting"]
        }
        if not result["page"]["WB apply"]:
            pin = broker._native("--slot", slot, "scope", "root", "-", "windows")["pin"]
            raw = broker._native("--slot", slot, "scope", "root", pin, "scan")["result"]["controls"]
            result["raw"] = len(raw)
            result["offscreen_fixture"] = sum(
                c["offscreen"] and c["name"].startswith("WB ") for c in raw
            )
    else:
        content = "WB-17-中文\nline two"
    field = match(controls, "set", **entry)
    before = live.observe(sid, field["ref"])["text"]
    if app != "demo":
        require(before == "WB-start", "unexpected initial value")
    act("set", field, text=content)
    controls = inventory(live, live.observe(sid))
    field = match(controls, "set", **entry)
    require(live.observe(sid, field["ref"])["text"] == content, "independent read failed")
    result["readback"] = True
    if button:
        act("click", match(controls, "click", **button))
        controls = inventory(live, live.observe(sid))
        require(any(c["name"] == expected for c in controls), "result label missing")
        result["response"] = True
    if app.startswith("chrome"):
        checkbox = match(controls, "toggle", name="WB ready")
        act("toggle", checkbox)
        controls = inventory(live, live.observe(sid))
        require(match(controls, "toggle", name="WB ready")["checked"] is True, "toggle failed")
        radio = match(controls, "select", name="WB south")
        act("select", radio)
        controls = inventory(live, live.observe(sid))
        require(match(controls, "select", name="WB south")["selected"] is True, "radio failed")
        result["form_controls"] = True
    result["outcome"] = "verified"


def run(app):
    result = {"app": app, "outcome": "incomplete"}
    exe = ROOT / "windows/bin/WinBackLab.exe"
    with subprocess.Popen(
        [str(exe), app],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        encoding="utf-8",
        errors="replace",
    ) as host:
        for line in host.stdout:
            if line.startswith("READY "):
                break
            if line.startswith(("VERSION ", "WINDOW ", "SETUP ")):
                print("LAB-setup", app, line.strip(), flush=True)
            if line.startswith("SETUP "):
                return result
        else:
            return result
        try:
            _, slot, pid = line.split()
            exercise(app, slot, int(pid), result)
        except (Refused, RuntimeError) as exc:
            result["issue"] = str(exc)
            result["uncertain"] = bool(getattr(exc, "uncertain", False))
        finally:
            host.stdin.write("stop\n")
            host.stdin.flush()
            result["foreground"] = json.loads(host.stdout.readline())
            host.wait(10)
    return result


def main():
    require(
        os.environ.get("WB_LAB") == "github-hosted"
        and os.environ.get("GITHUB_ACTIONS") == "true"
        and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch",
        "hosted Windows job only",
    )
    work = Path(os.environ["RUNNER_TEMP"]) / "wb-programs"
    work.mkdir(exist_ok=True)
    shutil.copyfile(Path(__file__).with_name("winback.html"), work / "winback.html")
    (work / "winback.txt").write_bytes(b"WB-start")
    for app in sys.argv[1:]:
        try:
            row = run(app)
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
            row = {
                "app": app,
                "outcome": "harness-error",
                "error": type(exc).__name__,
                "line": exc.__traceback__.tb_lineno,
            }
        print("LAB-result", json.dumps(row, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
