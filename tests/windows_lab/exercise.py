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

from checks import CORE, check

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bridge.native import Refused, Windows
from bridge.service import Service


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def exercise(app, slot, pid, result):
    call = Service(Windows(grants={app: slot})).call
    probe = call("winback_probe", dict(app=app))["probe"]
    require(probe["foreground"]["allowed"] and probe["session"] == "main", "wrong desktop")
    result["can_act"] = probe["canAct"]
    view = call("winback_open", dict(app=app))["observation"]
    require(view["pid"] == pid and not view["foreground_fallback"], "wrong target")
    sid = view["session"]

    def observe(**kwargs):
        return call("winback_observe", dict(session=sid, **kwargs))["observation"]

    def inventory(page=None):
        page = page or observe()
        items = list(page["controls"])
        while page["next_offset"] is not None:
            page = observe(offset=page["next_offset"])
            items.extend(page["controls"])
        return items

    controls = inventory(view)
    if app.startswith("chrome"):
        for _ in range(4):
            if any(c["name"] == "WB entry" and "read" in c["actions"] for c in controls):
                break
            time.sleep(0.6)
            controls = inventory()
    result["controls"] = len(controls)
    result["roles"] = dict(Counter(c["role"] for c in controls))
    result["actions"] = dict(Counter(a for c in controls for a in c["actions"]))
    result["dialog"] = any(w["dialog"] for w in view["windows"])

    def act(op, control, **args):
        result["stage"] = "plan-" + op
        intent = call("winback_plan", dict(session=sid, op=op, ref=control["ref"], **args))
        plan = intent["plan"]
        route = "win32-edit" if app == "notepad" else "uia"
        require(plan["route"] == route and not plan["submitted"], "unexpected route")
        result["route"] = route
        result["stage"] = "execute-" + op
        out = call("winback_execute", dict(ticket=intent["ticket"]))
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
        result["viewer_banner"] = any(
            "viewer mode" in c["name"].lower() or "view and print only" in c["name"].lower()
            for c in controls
        )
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
                if c["name"] == "Network proxy settings" and "click" in c["actions"]
            ]
            require(len(hits) == 1, "no unambiguous pre-login settings button")
            act("click", hits[0])
            time.sleep(1.2)
            info = call("winback_windows", dict(session=sid))["inventory"]
            result["settings_dialog"] = any(w["dialog"] for w in info["windows"])
            result["proxy_title"] = "proxy" in info["title"].lower()
            if result["settings_dialog"]:
                return
            after = inventory()
            result["after_buttons"] = [
                c["name"]
                for c in after
                if c["role"] == "button" and re.fullmatch(r"[A-Za-z .-]{1,38}", c["name"])
            ]
            result["after_controls"] = len(after)
            result["mode_label_changed"] = {
                c["name"] for c in after if c["role"] == "label" and "transfer" in c["name"].lower()
            } != {
                c["name"]
                for c in controls
                if c["role"] == "label" and "transfer" in c["name"].lower()
            }
            result["visible_text_changed"] = {(c["role"], c["name"]) for c in after} != {
                (c["role"], c["name"]) for c in controls
            }
        else:
            found = any("WB-Office-17" in c["name"] for c in controls)
            for c in controls:
                if not found and c["role"] == "document" and "read" in c["actions"]:
                    found = "WB-Office-17" in observe(ref=c["ref"])["text"]
            result["uia_marker"] = found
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
                after = inventory()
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
    else:
        content = "WB-17-中文\nline two"
    field = match(controls, "set", **entry)
    before = observe(ref=field["ref"])["text"]
    if app != "demo":
        require(before == "WB-start", "unexpected initial value")
    act("set", field, text=content)
    controls = inventory()
    field = match(controls, "set", **entry)
    require(observe(ref=field["ref"])["text"] == content, "independent read failed")
    result["readback"] = True
    if button:
        act("click", match(controls, "click", **button))
        controls = inventory()
        require(any(c["name"] == expected for c in controls), "result label missing")
        result["response"] = True
    if app.startswith("chrome"):
        checkbox = match(controls, "toggle", name="WB ready")
        act("toggle", checkbox)
        controls = inventory()
        require(match(controls, "toggle", name="WB ready")["checked"] is True, "toggle failed")
        radio = match(controls, "select", name="WB south")
        act("select", radio)
        controls = inventory()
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
            marker = result["foreground"].pop("office_marker", None)
            related = result["foreground"].pop("related", None)
            if related is not None:
                result["related"] = related
            if marker is not None:
                result["native_marker"] = marker
                result["document_marker"] = result.get("uia_marker", False) or marker == "verified"
                if (
                    result["document_marker"]
                    and result.get("view_selected")
                    and result.get("viewer_banner")
                ):
                    result["outcome"] = "verified"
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
    errors = []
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
        trial = work.parent / "qt-probe.txt"
        if trial.exists():
            print("LAB-qt InvokePattern pilot only", trial.read_text(), flush=True)
        if app in CORE:
            try:
                check(row, os.environ["WB_SWITCH"] == "true")
            except (KeyError, ValueError, TypeError) as exc:
                errors.append(f"{app} {exc}")
    if errors or not sys.argv[1:]:
        raise SystemExit("Windows desktop checks failed. " + " | ".join(errors))


if __name__ == "__main__":
    main()
