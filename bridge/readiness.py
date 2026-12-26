"""Read-only diagnostics. A configured alias is not authorization or proof of a usable UI."""

import os
from pathlib import Path

from .native import Refused

NEXT = {
    "not_built": "Run windows/Start.cmd locally to build the adapter.",
    "panel_closed": "Open the matching Windows panel.",
    "not_authorized": "Select and authorize a window in the local panel.",
    "expired": "Renew the grant and rebind the window.",
    "window_changed": "Check the original window and reauthorize it.",
    "wrong_desktop": "Run in the same active Windows console as the panel.",
    "minimized": "Have the user restore the target and return to another application.",
    "foreground": "Wait for the user to leave the target process.",
    "unknown_foreground": "Wait until the foreground can be identified.",
    "popup": "Have the user check the unexpected window.",
    "read_only": "Only inspect authorized content. Do not submit actions.",
    "requires_session": "Register this slot using --allow-app, then open its alias.",
    "probe_required": "Probe only the intended panel. Verify application, controls and permissions.",
    "authorized": "Check the current controls and require a valid action plan.",
    "unavailable": "Check adapter version, grant and window state locally.",
    "missing_dependencies": "Install the missing worker dependencies listed in missing.",
    "missing_app": "Check the locally registered executable.",
    "available_to_open": "Open a new private instance only for a requested task.",
    "inspect_session": "Observe the existing authorized session before acting.",
    "recipes_only": "Use installed recipes or configure --allow-app for live tasks.",
    "busy": "Check progress and wait. Do not replace another task or ticket.",
}


def result(state, **details):
    return dict(state=state, next=NEXT[state], **details)


def status_schema(backend):
    names = sorted(backend.live.grants)
    if not names and backend.platform == "windows":
        names = ["main"]
    return {"target": dict(type="string", enum=names)} if names else {}


def panel(backend, target):
    live = backend.live.grants
    slot = live[target] if live else "main"
    try:
        checked = backend._native("--slot", slot, "ready")
        state = checked["state"]
        if (
            checked.get("strictBackground") is not True
            or checked.get("foreground_fallback") is not False
            or state
            not in {
                "panel_closed",
                "not_authorized",
                "expired",
                "window_changed",
                "wrong_desktop",
                "minimized",
                "foreground",
                "unknown_foreground",
                "popup",
                "read_only",
                "unavailable",
                "authorized",
                "child_probe_required",
            }
        ):
            return result("unavailable")
        if state == "child_probe_required":
            return result("probe_required")
        if not live and checked.get("extended"):
            return result("requires_session")
        if state not in ("authorized", "read_only"):
            return result(state)
        info = backend.probe(app=target) if live else backend.probe()
        if info.get("strictBackground") is not True:
            return result("unavailable")
        if not info.get("foreground", {}).get("allowed"):
            return result("foreground")
        if not info.get("canAct") or not checked.get("canAct"):
            state = "read_only"
        return result(
            state,
            remaining_seconds=checked.get("remaining_seconds"),
            can_request_plan=state == "authorized",
            # Single-window probe exposes aggregate patterns. A named panel
            # supports additional windows. Its controls must be checked after binding.
            operations=info.get("operations", []) if not live else [],
        )
    except (KeyError, Refused, TypeError):
        return result("unavailable")


def diagnose(backend, status, target=None):
    names = backend.live.grants
    mode = (
        "goals"
        if backend.agents
        else "interactive"
        if names
        else ("single" if backend.platform == "windows" else "recipes")
    )
    if backend.platform == "windows":
        if not status["installed"]:
            report = result("not_built")
        elif target is None:
            report = result("probe_required")
        else:
            report = panel(backend, target)
    else:
        if "launchers" not in status or "worker_imports_ready" not in status:
            return dict(mode=mode, target=target, **result("unavailable"))
        missing = [
            name for name, found in status["launchers"].items() if not found and name != "tesseract"
        ]
        if not status["worker_imports_ready"]:
            missing.append("system_python_gi_xlib_pil_atspi")

        def available(name):
            binary = Path(names[name])
            return binary.is_file() and os.access(binary, os.X_OK)

        if missing:
            report = result("missing_dependencies", missing=missing)
        elif not names:
            report = result("recipes_only")
        elif target and not available(target):
            report = result("missing_app")
        elif target and any(s["app"] == target for s in status["interactive"]["sessions"]):
            report = result("inspect_session")
        else:
            report = result("available_to_open")
        report["executables"] = {name: available(name) for name in names}
        report["ocr_installed"] = status["launchers"].get("tesseract", False)
    return dict(mode=mode, target=target, **report)
