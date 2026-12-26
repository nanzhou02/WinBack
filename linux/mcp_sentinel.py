#!/usr/bin/env python3
"""Monitor a private surrogate foreground during a trusted local MCP client run.

Usage: python3 linux/mcp_sentinel.py --out EMPTY_DIRECTORY [--moving|--switching] -- COMMAND ...
The command inherits a disposable X display and bus. This tests desktop isolation,
not a system security boundary. Use synthetic data; command.log contains client output.
All timestamps use the host's monotonic nanosecond clock.
"""

import argparse
import contextlib
import csv
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def terminate(proc):
    """Only stop the process group created by this harness."""
    if proc.poll() is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()


def single_editor(desk, out):
    from winback import bench

    path = out / "foreground.txt"
    with path.open("xb") as file:
        file.write(bench.MARKER)
    front = desk.launch(["mousepad", "--disable-server", str(path)], path.name)
    bench.place(front, x=540, y=55, width=650, height=570)
    front.move(310, 260)
    time.sleep(0.22)
    for key in ("a", "c", "End"):
        front.chord("Control_L", key)
        time.sleep(0.12)
    return front


def monitor(desk, out, moving, command, report, timeout):
    from winback.desktop import Stop

    if report.get("switching"):
        import switch_typist

        front, type_stream = switch_typist.setup(desk, out), switch_typist.type_stream
    else:
        from winback import bench

        front, type_stream = single_editor(desk, out), bench.type_stream
    report.update(display=desk.name, server_pid=desk.server)

    started, stop = threading.Event(), threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        writer = pool.submit(
            type_stream, front, out, started, stop, moving, deadline_seconds=timeout + 20
        )
        try:
            if not started.wait(5):
                raise Stop("foreground input did not start")
            with (out / "command.log").open("xb") as log:
                report["start_ns"] = time.monotonic_ns()
                proc = subprocess.Popen(
                    command,
                    cwd=ROOT,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                try:
                    deadline = time.monotonic() + timeout
                    while proc.poll() is None:
                        if writer.done():
                            writer.result()
                            raise Stop("input stopped before the command exited")
                        if time.monotonic() >= deadline:
                            raise Stop(f"command exceeded {timeout} seconds")
                        time.sleep(0.02)
                finally:
                    terminate(proc)
                    report.update(end_ns=time.monotonic_ns(), command_exit=proc.returncode)
        finally:
            stop.set()
            report["foreground"] = writer.result(timeout=10)

    with (out / "input.csv").open(newline="") as stream:
        times = [int(row["sent_ns"]) for row in csv.DictReader(stream)]
    report["concurrent_keys"] = sum(report["start_ns"] < t < report["end_ns"] for t in times)
    if report["command_exit"] != 0:
        raise Stop("client exited unsuccessfully; see command.log")


def worker():
    from winback.desktop import Stop, session

    out, result = map(Path, sys.argv[1:3])
    moving = sys.argv[3] == "moving"
    timeout = int(sys.argv[4])
    report = dict(
        ok=False, moving=moving, start_ns=None, end_ns=None, command_exit=None, foreground=None
    )
    if sys.argv[3] == "switching":
        report["switching"] = True
    try:
        with session() as desk:
            monitor(desk, out, moving, sys.argv[5:], report, timeout)
        report["ok"] = True
    except Stop as exc:
        report["error"] = str(exc)
    except Exception as exc:
        # Never copy arbitrary process arguments, environment, or output into reports.
        report["error"] = type(exc).__name__ + " during foreground check"
    with result.open("x") as file:
        json.dump(report, file)


def main():
    from winback.runner import environment

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="existing empty directory")
    parser.add_argument(
        "--timeout", type=int, default=150, help="trusted client runtime in seconds, from 10 to 900"
    )
    motion = parser.add_mutually_exclusive_group()
    motion.add_argument(
        "--moving", action="store_true", help="alternate foreground pointer positions"
    )
    motion.add_argument(
        "--switching",
        action="store_true",
        help="switch test editors and paste synthetic Chinese text",
    )
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not 10 <= args.timeout <= 900:
        parser.error("--timeout must be within 10..900")
    if len(args.command) < 2 or args.command[0] != "--":
        parser.error("expected -- followed by a trusted local client command")
    out = args.out.resolve()
    if not out.is_dir() or any(out.iterdir()):
        parser.error("--out must be an existing empty directory")
    report = {"ok": False, "error": "sentinel startup failed; see sentinel.log"}
    with tempfile.TemporaryDirectory(prefix="wb-sentinel-", dir="/tmp") as temp:
        base = Path(temp)
        result = base / "result.json"
        cmd = [
            sys.executable,
            "-B",
            "-c",
            "import sys; from winback.live_worker import supervise_display; "
            "sys.exit(supervise_display(sys.argv[1:], 275))",
            sys.executable,
            "-B",
            "-c",
            "import mcp_sentinel; mcp_sentinel.worker()",
            str(out),
            str(result),
            "moving" if args.moving else "switching" if args.switching else "stationary",
            str(args.timeout),
            *args.command[1:],
        ]
        with (out / "sentinel.log").open("xb") as log:
            proc = subprocess.Popen(
                cmd,
                cwd=HERE,
                env=environment(base / "private"),
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                code = proc.wait(timeout=args.timeout + 45)
                if result.is_file():
                    report = json.loads(result.read_text())
                    if code:
                        report.update(ok=False, supervisor_exit=code)
                        report.setdefault("error", "display supervisor failed; see sentinel.log")
            except subprocess.TimeoutExpired:
                report["error"] = "sentinel exceeded its deadline"
            finally:
                terminate(proc)
    with (out / "report.json").open("x") as file:
        json.dump(report, file, indent=2, ensure_ascii=False)
        file.write("\n")
    print(json.dumps({"ok": report["ok"], "report": str(out / "report.json")}))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
