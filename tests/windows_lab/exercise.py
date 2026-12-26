"""Run the production broker in an isolated, logged-in Windows runner."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from checks import OFFICE

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bridge.native import Refused, Windows
from bridge.service import Service


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def exercise(app, slot, pid, result, host):
    require(app in ("chrome", "chrome-app", "notepad", "demo"), "unrecognized control")
    backend = Windows(grants={app: slot})
    svc = Service(backend)
    call = svc.call
    probe = call("winback_probe", dict(app=app))["probe"]
    require(probe["foreground"]["allowed"] and probe["session"] == "main", "wrong desktop")
    view = call("winback_open", dict(app=app))["observation"]
    require(view["pid"] == pid and not view["foreground_fallback"], "wrong target")
    sid = view["session"]

    def entry():
        for _ in range(4):
            rows = call("winback_observe", dict(session=sid))["observation"]["controls"]
            matches = [
                c
                for c in rows
                if "set" in c["actions"]
                and (
                    app == "notepad"
                    or (app.startswith("chrome") and c["name"] == "WB entry")
                    or (app == "demo" and c["automation_id"] == "Query")
                )
            ]
            if len(matches) == 1:
                ref = matches[0]["ref"]
                data = call("winback_observe", dict(session=sid, ref=ref))["observation"]
                return ref, data["text"]
            time.sleep(0.5)
        raise RuntimeError("field not unique")

    ref, before = entry()
    require(app == "demo" or before == "WB-start", "foreign text")
    intent = call("winback_plan", dict(session=sid, op="set", ref=ref, text="must-not-be-written"))
    bound = svc.pending[-1]
    require(
        not intent["submitted"] and bound.args[0] == "set" and bound.args[2], "no native ticket"
    )
    result["provider"] = intent["plan"]["provider"]
    result["stage"] = "takeover"
    host.stdin.write("take\n")
    host.stdin.flush()
    require(host.stdout.readline().strip() == "TAKEN", "deliberate user switch failed")

    def owned():
        p = call("winback_probe", dict(app=app))["probe"]
        return p["foreground"]["state"] == "target" and not p["foreground"]["allowed"]

    require(owned(), "target is not the current foreground")
    result["user_in_target"] = True
    for reason, flag in (
        ("focus policy", "execution_blocked"),
        ("already spent", "replay_blocked"),
    ):
        try:
            call("winback_execute", dict(ticket=intent["ticket"]))
        except Refused as exc:
            require(not exc.uncertain and reason in exc.reason, "unexpected refusal " + exc.reason)
            result[flag] = True
        else:
            raise RuntimeError("unexpected write")
    require(owned(), "user lost target")
    # The MCP check stopped before dispatch. Test the native boundary
    # independently using the yet-unused original native intent.
    try:
        backend._native("--slot", slot, "scope", "root", bound.pin, "run", *bound.args)
    except Refused as exc:
        require(
            not exc.uncertain and "前台" in exc.reason, "unexpected native response " + exc.reason
        )
        result["native_blocked"] = True
    else:
        raise RuntimeError("unexpected native write")
    require(owned() and entry()[1] == before and owned(), "changed focus or text")
    result.update(original_unchanged=True, submissions=[], outcome="verified-takeover")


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
            exercise(app, slot, int(pid), result, host)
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
            f = row["foreground"]
            if not (
                row["outcome"] == "verified-takeover"
                and not row.get("issue")
                and f["lost_focus"] == 1
                and f["target_samples"] > 0
                and f["foreign_events"] >= 1
                and not f["clean"]
                and f["exact"]
                and f["pointer_changes"] == 0
                and f["unknown"] == 0
                and f["clipboard_changes"] == 0
                and f["input_errors"] == 0
            ):
                raise ValueError("control not detected")
        except (KeyError, ValueError, TypeError) as exc:
            errors.append(f"{app} {exc}")
    if errors or not sys.argv[1:]:
        raise SystemExit("Windows desktop checks failed. " + " | ".join(errors))


if __name__ == "__main__":
    main()
