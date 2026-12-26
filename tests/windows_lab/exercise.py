"""Run the production broker in an isolated, logged-in Windows runner."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

from checks import OFFICE, WEIXIN_PROVIDER, check

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bridge.native import Refused, Windows
from bridge.service import Service


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def weixin_navigation(call, sid, view, inventory, result):
    """Exercise the published interface only. Do not log raw controls or frames."""
    settings, back = "Network proxy settings", "Back"
    transfer, close, save, toggle = "Transfer files only", "Close", "Save", "Use proxy"
    names = {r["name"] for r in view["controls"] if r["role"] == "button"}
    result["cjk_buttons"] = sum(bool(re.search("[一-鿿]", n)) for n in names)
    result["language"] = "zh" if "网络代理设置" in names else "en" if settings in names else "unknown"
    if result["language"] == "zh":
        settings, back = "网络代理设置", "返回"
        transfer, close, save, toggle = "仅传输文件", "关闭", "保存", "使用代理"
    require(result["can_act"] and not result["dialog"], "wrong navigation grant")
    result.update(submissions=[], pages=[], providers=[], denied=[], route="weixin-button")

    def page(rows, name):
        buttons = [r for r in rows if r["role"] == "button" and r["enabled"]]
        wanted = (settings, transfer, close) if name == "login" else (back, save, close)
        require(
            all(sum(b["name"] == n for b in buttons) == 1 for n in wanted),
            "unknown page",
        )
        choices = [c for c in rows if c["actions"]]
        require(
            len(choices) == 1
            and choices[0]["name"] == wanted[0]
            and choices[0]["actions"] == ["click"],
            "incomplete navigation restriction",
        )
        if name == "proxy":
            controls = [r for r in rows if r["name"] == toggle and r["role"] == "check box"]
            require(
                len(controls) == 1 and not controls[0]["actions"],
                "missing read-only switch",
            )
            require(controls[0].get("checked") is not True, "unexpected proxy configuration")
        return choices[0]

    def refusal(tool, **args):
        try:
            call(tool, args)
        except Refused as exc:
            require(not exc.uncertain, "ambiguous negative test")
            return
        raise RuntimeError("restricted request succeeded")

    def record(row, name):
        require(
            row["submitted"]
            and row["verified"]
            and row["page"] == name
            and row["provider"] == WEIXIN_PROVIDER
            and row["route"] == result["route"]
            and row["action"] == "click"
            and row["window_ref"] == view["window_ref"],
            "unverified Weixin response",
        )
        result["providers"].append(row["provider"])
        result["pages"].append(row["page"])
        result["submissions"].append(row["action"])

    current = inventory(view)
    for index, name in enumerate(("proxy", "login", "proxy", "login")):
        result["stage"] = "inspect-before-" + name
        control = page(current, "login" if name == "proxy" else "proxy")
        if index < 2:
            for label in (transfer, close) if index == 0 else (save, toggle):
                denied = next(
                    c
                    for c in current
                    if c["name"] == label and c["role"] in ("button", "check box")
                )
                refusal(
                    "winback_plan",
                    session=sid,
                    op="toggle" if label == toggle else "click",
                    ref=denied["ref"],
                )
                result["denied"].append(label)
        result["stage"] = "plan-" + name
        selector = dict(ref=control["ref"]) if index < 2 else dict(target=control["name"])
        intent = call("winback_plan", dict(session=sid, op="click", **selector))
        plan = intent["plan"]
        require(
            plan["route"] == result["route"]
            and plan["provider"] == WEIXIN_PROVIDER
            and plan["control"]["name"] == control["name"]
            and not plan["submitted"],
            "unexpected Weixin plan",
        )
        result["stage"] = "run-" + name
        out = call("winback_execute", dict(ticket=intent["ticket"]))
        record(out["result"], name)
        if index == 0:
            refusal("winback_execute", ticket=intent["ticket"])
            result["replay_blocked"] = True
        current = inventory()
        page(current, name)

    # The final round trip goes through the same client-planning loop used
    # by an agent. Decisions are fixed for this repeatable test, no model API.
    result["stage"] = "goal"
    check = dict(app="wechat-click", source="control", role="button", name=settings, enabled=True)
    task = call(
        "winback_goal",
        dict(
            mode="client",
            goal="Inspect proxy controls and return without saving",
            scope=[dict(session=sid, read=True, targets=[settings, back])],
            checks=[check],
        ),
    )["task"]
    for decision in (
        dict(
            op="press",
            app="wechat-click",
            target=settings,
            plan=["Inspect settings", "Return"],
        ),
        dict(op="press", app="wechat-click", target=back),
        dict(op="finish", summary="Returned to login"),
    ):
        task = call("winback_advance", dict(turn=task["turn"], decision=decision))["task"]
        require(task["state"] != "stopped", "navigation goal stopped")
    require(task["state"] == "complete" and task["actions"] == 2, "goal did not complete")
    for step, label in zip(task["steps"], ("proxy", "login"), strict=True):
        require(
            step["observed_change"]
            and step["verified"]
            and step["page"] == label
            and step["action"] == "click"
            and step["provider"] == WEIXIN_PROVIDER
            and step["route"] == result["route"]
            and step["window"] == view["window"],
            "wrong goal evidence",
        )
        result["providers"].append(step["provider"])
        result["pages"].append(step["page"])
        result["submissions"].append(step["action"])
    page(inventory(), "login")
    result.update(goal_verified=True, outcome="verified", stage="complete")


def weixin_user_control(host, slot, pid, result):
    """Separate controls. Neither refusal is a successful submission."""
    app = "wechat-click"
    name = "网络代理设置" if result.get("language") == "zh" else "Network proxy settings"
    backend = Windows(grants={app: slot})
    svc = Service(backend)
    call = svc.call
    view = call("winback_open", dict(app=app))["observation"]
    sid = view["session"]
    require(view["pid"] == pid, "wrong test client")
    checks = result["user_control"] = {}

    def request(command, expected):
        host.stdin.write(command + "\n")
        host.stdin.flush()
        require(host.stdout.readline().strip() == expected, "failed test gesture " + command)

    def denied(invoke, reason):
        try:
            invoke()
        except Refused as exc:
            require(not exc.uncertain and reason in exc.reason, "unexpected refusal " + exc.reason)
            return True
        raise RuntimeError("unexpected Weixin submission")

    for test in ("hold", "take"):
        intent = call("winback_plan", dict(session=sid, op="click", target=name))
        bound = svc.pending[-1]
        require(intent["plan"]["provider"] == WEIXIN_PROVIDER, "wrong control plan")
        request(test, "HELD" if test == "hold" else "TAKEN")

        def execute():
            return call("winback_execute", dict(ticket=intent["ticket"]))

        checks[test] = denied(execute, "鼠标正被占用" if test == "hold" else "focus policy")
        checks[test + "_spent"] = denied(execute, "already spent")
        if test == "hold":
            request("release", "RELEASED")
        else:
            # The broker refused before native dispatch. Check the original,
            # unused native plan independently while the user owns Weixin.
            checks["native_take"] = denied(
                lambda: backend._native("--slot", slot, "scope", "root", bound.pin, "run", *bound.args),
                "前台",
            )
        controls = call("winback_observe", dict(session=sid))["observation"]["controls"]
        require([r["name"] for r in controls if "click" in r["actions"]] == [name], "page changed")
        checks[test + "_unchanged"] = True


def exercise(app, slot, pid, result):
    visual = {app} if app == "powerpoint" else set()
    call = Service(Windows(grants={app: slot}, agents={app}, visual=visual)).call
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

    if app == "wechat-click":
        return weixin_navigation(call, sid, view, inventory, result)

    if app in ("wechat", "wechat-classic"):
        # Do not log the UI tree, QR data, strings from the user or screenshots.
        classic = app == "wechat-classic"
        names = [
            "Transfer files only",
            "Settings" if classic else "Network proxy settings",
            "Close",
        ]
        result["labels"] = [name for name in names if any(c["name"] == name for c in controls)]
        require(not result["dialog"] and not probe["canAct"], "expected read-only login window")
        require(len(result["labels"]) == len(names), "unknown login window")
        if classic:
            native = Windows()._native("--slot", slot, "auto", "click", names[0])
            require("ticket" in native and native["ticket"] is None, "native ticket was issued")
            try:
                call("winback_plan", dict(session=sid, op="click", target=names[0]))
            except Refused as exc:
                require(not exc.uncertain and "read-only" in exc.reason, "wrong refusal")
            else:
                raise RuntimeError("MCP ticket was issued")
            result["write_blocked"] = True
        result["stage"] = "verify-available-controls"
        checks = [
            dict(app=app, source="control", role="button", name=n, enabled=True) for n in names
        ]
        task = call(
            "winback_goal",
            dict(
                mode="client",
                goal="Identify available pre-login controls without signing in",
                scope=[dict(session=sid, read=True)],
                checks=checks,
            ),
        )["task"]
        task = call(
            "winback_advance",
            dict(
                turn=task["turn"],
                decision=dict(
                    op="finish", plan=["Inspect controls"], summary="Checked login controls"
                ),
            ),
        )["task"]
        require(task["state"] == "complete" and task["actions"] == 0, "read-only checks failed")
        result["checks_passed"] = sum(r["passed"] for r in task["verification"]["results"])
        result["submissions"] = []
        result["outcome"] = "verified-read-only"
        return

    if app in OFFICE:
        result["viewer_banner"] = any(
            "viewer mode" in c["name"].lower() or "view and print only" in c["name"].lower()
            for c in controls
        )
        result["fixture_title"] = "winback" in view["title"].lower()
        require(
            result["viewer_banner"] and result["fixture_title"] and not result["dialog"],
            "expected our document in Viewer Mode",
        )
        found = any("WB-Office-17" in c["name"] for c in controls)
        for c in controls:
            if not found and c["role"] == "document" and "read" in c["actions"]:
                found = "WB-Office-17" in observe(ref=c["ref"])["text"]
        result["uia_marker"] = found
        if app == "powerpoint":
            # Only the known generated slide window. No screenshot or OCR
            # output leaves this process or becomes evidence in the logs.
            try:
                frame = observe(visual=True)
                letters = "".join(w["word"] for w in frame["ocr"])
                result["ocr_marker"] = "WBOFFICE17" in re.sub("[^A-Z0-9]", "", letters.upper())
                result["ocr_count"] = len(frame["ocr"])
            except Refused as exc:
                result["ocr_issue"] = exc.reason[:80]
        tabs = [
            c
            for c in controls
            if c["role"] == "page tab"
            and c["name"] == "View"
            and "select" in c["actions"]
            and c.get("selected") is False
        ]
        require(len(tabs) == 1, "no unique View tab")
        act("select", tabs[0])
        after = inventory()
        result["view_selected"] = (
            sum(
                c["role"] == "page tab" and c["name"] == "View" and c.get("selected") is True
                for c in after
            )
            == 1
        )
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
            if marker is not None:
                result["native_marker"] = marker
                result["document_marker"] = (
                    result.get("uia_marker", False)
                    or marker == "verified"
                    or result.get("ocr_marker", False)
                )
                if (
                    result["document_marker"]
                    and result.get("view_selected")
                    and result.get("viewer_banner")
                ):
                    result["outcome"] = "verified"
            if app == "wechat-click" and result["foreground"]["clean"]:
                try:
                    if result["outcome"] == "verified":
                        weixin_user_control(host, slot, int(pid), result)
                except (Refused, RuntimeError) as exc:
                    result["issue"] = str(exc)
                finally:
                    if host.poll() is None:
                        host.stdin.write("done\n")
                        host.stdin.flush()
            status = host.wait(10)
            if status and not result.get("issue"):
                result["issue"] = "test host returned " + str(status)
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
            if app in OFFICE:
                suffix = {"word": "docx", "excel": "xlsx", "powerpoint": "pptx"}[app]
                fixture = work / ("winback." + suffix)
                original = hashlib.sha256(fixture.read_bytes()).digest()
            row = run(app)
            if app in OFFICE:
                row["file_unchanged"] = original == hashlib.sha256(fixture.read_bytes()).digest()
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
            row = {
                "app": app,
                "outcome": "harness-error",
                "error": type(exc).__name__,
                "line": exc.__traceback__.tb_lineno,
            }
        print("LAB-result", json.dumps(row, sort_keys=True), flush=True)
        try:
            check(row, os.environ["WB_SWITCH"] == "true")
        except (KeyError, ValueError, TypeError) as exc:
            errors.append(f"{app} {exc}")
    if errors or not sys.argv[1:]:
        raise SystemExit("Windows desktop checks failed. " + " | ".join(errors))


if __name__ == "__main__":
    main()
