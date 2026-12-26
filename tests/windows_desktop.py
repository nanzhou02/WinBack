"""Opt-in Windows 10/11 foreground check, restricted to the local WinBack Demo.

Run from the project root with the MCP Python environment and an explicitly
authorized main-desktop demo panel. No simulated keystrokes, clipboard reads,
global hooks, screen captures, window activation or pointer injection.
"""

import argparse
import ctypes
import json
import os
import platform
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bridge.native import Refused, Windows
from bridge.service import Service
from bridge.windows_live import slots

ROOT = Path(__file__).resolve().parents[1]


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def demo_path(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    handle = kernel.OpenProcess(0x1000, False, pid)
    require(handle, "Cannot verify the selected program")
    try:
        size = wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        require(
            kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)),
            "Cannot verify the selected program path",
        )
        return Path(buf.value).resolve(strict=True)
    finally:
        kernel.CloseHandle(handle)


class Monitor(threading.Thread):
    def __init__(self, pid):
        super().__init__(daemon=True)
        self.target = pid
        self.done = threading.Event()
        self.previous = None
        self.data = dict(
            samples=0,
            unrelated_switches=0,
            target_samples=0,
            unknown=0,
            pointer_changes=0,
            clipboard_sequence_changes=0,
            max_sample_gap_ms=0,
        )
        self.api = ctypes.WinDLL("user32", use_last_error=True)
        self.api.GetForegroundWindow.restype = wintypes.HWND
        self.api.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.api.GetClipboardSequenceNumber.restype = wintypes.DWORD

    def sample(self):
        a = self.api
        hwnd = a.GetForegroundWindow()
        pid = wintypes.DWORD()
        p = wintypes.POINT()
        seq = a.GetClipboardSequenceNumber()
        if not (
            hwnd
            and a.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            and pid.value
            and a.GetCursorPos(ctypes.byref(p))
            and seq
        ):
            self.data["unknown"] += 1
            return
        now = time.perf_counter()
        self.data["samples"] += 1
        self.data["target_samples"] += pid.value == self.target
        if self.previous:
            last, old, owner, x, y, number = self.previous
            self.data["max_sample_gap_ms"] = max(
                self.data["max_sample_gap_ms"], round((now - last) * 1000, 2)
            )
            self.data["unrelated_switches"] += old != hwnd and self.target not in (owner, pid.value)
            self.data["pointer_changes"] += (p.x, p.y) != (x, y)
            self.data["clipboard_sequence_changes"] += number != seq
        self.previous = (now, hwnd, pid.value, p.x, p.y, seq)

    def run(self):
        try:
            while not self.done.is_set():
                self.sample()
                self.done.wait(0.025)
        except Exception:
            self.data["unknown"] += 1


def exercise(slot, rounds, report):
    backend = Windows(grants=slots(["demo=" + slot]), agents=["demo"])
    meta = backend._native("--slot", slot, "scope", "root", "-", "windows")
    require(
        meta.get("session") == "main"
        and meta.get("program") == "WinBackDemo"
        and meta["canAct"]
        and len(meta["windows"]) == 1
        and meta["windows"][0]["title"] == "WinBack Demo"
        and demo_path(meta["pid"]) == (ROOT / "windows/bin/WinBackDemo.exe").resolve(strict=True),
        "Only an authorized local WinBack Demo on the main desktop is accepted",
    )
    service = Service(backend)
    opened = service.call("winback_open", dict(app="demo"))["observation"]
    sid = opened["session"]
    require(
        backend.live._check(sid).epoch == meta["grant"] and opened["pid"] == meta["pid"],
        "Panel changed",
    )
    print(
        "Switch to an unrelated app and keep typing. Sampling begins in five seconds.", flush=True
    )
    time.sleep(5)
    monitor = Monitor(meta["pid"])
    report["foreground"] = monitor.data
    monitor.start()
    try:
        for index in range(rounds):
            require(
                not monitor.data["unknown"] and not monitor.data["target_samples"],
                "Target or unknown foreground",
            )
            tag = "WB-00" + str(1 + index % 2)
            label = "已找到 " + tag
            effect = dict(source="control", role="label", name=label, present=True)
            state = service.call(
                "winback_goal",
                dict(
                    goal="Verify one synthetic record",
                    mode="client",
                    scope=[dict(session=sid, edit=True, read=True, targets=["查询"])],
                    checks=[
                        dict(app="demo", **effect),
                        dict(app="demo", source="field", role="text", name="记录编号", equals=tag),
                    ],
                ),
            )["task"]
            require(state["state"] == "waiting", "Cannot inspect the demo")
            items = state["context"]["observations"]["demo"]["items"]
            fields = [i for i in items if i.get("field") and i["name"] == "记录编号"]
            require(
                len(fields) == 1 and all(i["name"] != label for i in items),
                "Reset the demo and start a fresh run",
            )
            for decision in [
                dict(
                    plan=["Enter a test ID", "Check the result"],
                    app="demo",
                    op="set",
                    field=fields[0]["id"],
                    text=tag,
                ),
                dict(op="press", app="demo", target="查询", until=effect, timeout_ms=8000),
                dict(op="finish", summary="Synthetic query complete"),
            ]:
                require(
                    state["state"] == "waiting" and not state["context"]["rejection"],
                    "Unexpected demo state",
                )
                state = service.call(
                    "winback_advance", dict(turn=state["turn"], decision=decision)
                )["task"]
                if state["state"] == "stopped":
                    break
            report["rounds"].append(
                dict(
                    state=state["state"],
                    actions=state["actions"],
                    maybe_submitted=state["maybe_submitted"],
                    elapsed_ms=round((state.get("end_ns", 0) - state.get("start_ns", 0)) / 1e6, 2),
                )
            )
            require(
                state["state"] == "complete"
                and state["actions"] == 2
                and not state["maybe_submitted"],
                "Query incomplete. Inspect manually. Do not retry",
            )
    finally:
        monitor.done.set()
        monitor.join()
        backend.live.close()
    require(
        monitor.data["samples"] > 0
        and not monitor.data["target_samples"]
        and not monitor.data["unknown"],
        "Foreground check failed or was inconclusive",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--slot", default="main")
    parser.add_argument("--rounds", type=int, choices=range(1, 21), default=3)
    parser.add_argument(
        "--stationary",
        action="store_true",
        help="require no cursor movement or clipboard sequence changes",
    )
    parser.add_argument("--out", type=Path, required=True, help="new JSON log only")
    args = parser.parse_args()
    if os.name != "nt" or sys.platform != "win32":
        parser.error("This check requires a local interactive Windows desktop")
    report = dict(version=platform.version(), rounds=[], ok=False, stationary=args.stationary)
    with args.out.open("x", encoding="utf-8") as output:
        try:
            exercise(args.slot, args.rounds, report)
            if args.stationary:
                require(
                    not report["foreground"]["pointer_changes"]
                    and not report["foreground"]["clipboard_sequence_changes"],
                    "Cursor or clipboard changed during the stationary run",
                )
            report["ok"] = True
        except (RuntimeError, Refused) as exc:
            report["error"] = str(exc)[:240]
        finally:
            json.dump(report, output, ensure_ascii=False, indent=2)
    print("PASS" if report["ok"] else "STOP", args.out)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
