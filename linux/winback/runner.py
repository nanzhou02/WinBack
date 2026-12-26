"""Start fresh private X servers only. No access to an existing desktop or bus."""

import argparse
import bisect
import contextlib
import csv
import datetime
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

APPS = {"write": "mousepad", "multiply": "mate-calc", "folder": "thunar", "rectangle": "inkscape"}


def probe_request(app, label=None, aliases=None):
    """Only the local service owner can register a diagnostic executable."""
    aliases = aliases or {}
    if app not in APPS.values() and app not in aliases:
        raise ValueError("unknown application")
    if label is not None and (
        not isinstance(label, str)
        or not 1 <= len(label) <= 160
        or not label.strip()
        or not label.isprintable()
    ):
        raise ValueError("expected a printable, non-empty label")
    request = dict(op="probe", app=app, label=label)
    if app in aliases:
        request["probe_binary"] = str(aliases[app])
    return request


def validate(job):
    if not isinstance(job, dict):
        raise ValueError("job must be an object")
    op = job.get("op")
    if op == "write" and set(job) == {"op", "text"}:
        text = job["text"]
        if (
            isinstance(text, str)
            and 0 < len(text) <= 20000
            and "\0" not in text
            and "\r" not in text
        ):
            return job
    if op == "multiply" and set(job) == {"op", "a", "b"}:
        if all(type(n) is int and 1 <= n <= 99 for n in (job["a"], job["b"])):
            return job
    if op == "folder" and set(job) == {"op", "name"}:
        if isinstance(job["name"], str) and re.fullmatch(r"[a-z][a-z0-9-]{0,35}", job["name"]):
            return job
    if op == "rectangle" and set(job) == {"op", "end"}:
        end = job["end"]
        if isinstance(end, list) and len(end) == 2 and all(type(n) in (int, float) for n in end):
            if 0.46 <= end[0] <= 0.64 and 0.50 <= end[1] <= 0.69:
                return job
    raise ValueError("unsupported job or parameters, see README.md")


def environment(directory):
    env = {
        k: os.environ[k]
        for k in (
            "PATH",
            "PYTHONPATH",
            "GI_TYPELIB_PATH",
            "LD_LIBRARY_PATH",
            "GSETTINGS_SCHEMA_DIR",
            "XDG_DATA_DIRS",
        )
        if k in os.environ
    }
    for name, path in [
        ("HOME", "home"),
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_CACHE_HOME", "cache"),
        ("XDG_DATA_HOME", "share"),
        ("XDG_STATE_HOME", "state"),
        ("TMPDIR", "tmp"),
        ("XDG_RUNTIME_DIR", "runtime"),
        ("INKSCAPE_PROFILE_DIR", "inkscape"),
    ]:
        (directory / path).mkdir(mode=0o700, parents=True)
        env[name] = str(directory / path)
    env.update(
        WB_VIRTUAL="1",
        LANG="C.UTF-8",
        LC_ALL="C.UTF-8",
        GTK_MODULES="gail:atk-bridge",
        GTK_USE_PORTAL="0",
        NO_AT_BRIDGE="0",
        GDK_BACKEND="x11",
        XDG_SESSION_TYPE="x11",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONNOUSERSITE="1",
        OMP_THREAD_LIMIT="2",
    )
    return env


@contextlib.contextmanager
def worker(mode, signals, out, number, *, python=sys.executable, read_only=False):
    cmd = [
        "xvfb-run",
        "-a",
        "-n",
        str(number),
        "-s",
        "-screen 0 1280x900x24 -nolisten tcp",
        "dbus-run-session",
        "--",
        python,
        "-m",
        "winback.worker",
        mode,
        str(out),
        str(signals),
    ]
    env = environment(signals / mode)
    if read_only:
        env["WB_PROBE_ONLY"] = "1"
    with (out / (mode + ".log")).open("x") as log:
        proc = subprocess.Popen(
            cmd,
            cwd=Path(__file__).resolve().parent.parent,
            start_new_session=True,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            yield proc
        finally:
            if proc.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
            log_path = signals / mode / "home" / "apps.log"
            if proc.returncode and log_path.exists():
                shutil.copyfile(log_path, out / (mode + "-apps.log"))


def collect(proc, mode, signals, limit=65):
    if proc.wait(timeout=limit):
        raise RuntimeError("worker failed, see " + mode + ".log")
    return json.loads((signals / (mode + ".json")).read_text())


def run(out, job=None, moving=False, *, python=sys.executable):
    with TemporaryDirectory(prefix="wb-", dir="/tmp") as tmp:
        signals = Path(tmp)
        if job:
            (signals / "job.json").write_text(json.dumps(job))
            with worker(
                "job", signals, out, 235, python=python, read_only=job["op"] == "probe"
            ) as proc:
                return collect(proc, "job", signals)
        if moving:
            (signals / "moving").touch()
        with worker("reference", signals, out, 215) as ref:
            limit = time.monotonic() + 40
            while not (signals / "ready").exists():
                if ref.poll() is not None or time.monotonic() > limit:
                    raise RuntimeError("reference not ready, see reference.log")
                time.sleep(0.08)
            try:
                with worker("graphics", signals, out, 225) as graphics:
                    g = collect(graphics, "graphics", signals)
            finally:
                (signals / "finished").touch()
            r = collect(ref, "reference", signals, 25)
        if r["display"] == g["display"] or r["server_pid"] == g["server_pid"]:
            raise RuntimeError("displays were not isolated")
        with (out / "input.csv").open() as f:
            sent = [int(row["sent_ns"]) for row in csv.DictReader(f)]
        for task in r["apps"] + g["apps"]:
            count = sum(task["start_ns"] < ts < task["end_ns"] for ts in sent)
            if count == 0:
                raise RuntimeError("no concurrent typing during " + task["name"])
            task.update(concurrent_keys=count)
            for step in task["steps"]:
                i = bisect.bisect_left(sent, step["time_ns"])
                if i == 0 or i >= len(sent):
                    raise RuntimeError("action outside input stream: " + task["name"])
                step["surrounding_keys_ms"] = round((sent[i] - sent[i - 1]) / 1e6, 2)
        return dict(reference=r, graphics=g)


def main():
    parser = argparse.ArgumentParser(description="WinBack Linux · isolated GUI jobs")
    parser.add_argument("mode", choices=["test", "run", "probe"])
    parser.add_argument(
        "plan", nargs="?", type=Path, help="JSON file or - for run, application name for probe"
    )
    parser.add_argument("--label", help="exact control or OCR label to probe")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    parser.add_argument(
        "--moving", action="store_true", help="simulate user pointer motion during a test"
    )
    args = parser.parse_args()
    if args.mode != "test" and args.moving:
        parser.error("--moving only applies to test")
    if (args.mode != "test") != bool(args.plan):
        parser.error("run requires a plan, probe requires an application name")
    if args.label is not None and args.mode != "probe":
        parser.error("--label requires probe")
    try:
        job = None
        if args.mode == "probe":
            job = probe_request(str(args.plan), args.label)
        elif args.plan:
            data = (
                sys.stdin.read(150001)
                if str(args.plan) == "-"
                else args.plan.read_text(encoding="utf-8")
            )
            if len(data) > 150000:
                raise ValueError("job too large")
            job = validate(json.loads(data))
        out = args.out.resolve()
        out.mkdir(mode=0o700, parents=True, exist_ok=False)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    report = dict(
        date_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(), mode=args.mode, ok=False
    )
    try:
        report.update(run(out, job, args.moving))
        report["ok"] = True
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        report["error"] = str(exc)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            dict(ok=report["ok"], report=str(out / "report.json"), error=report.get("error")),
            ensure_ascii=False,
        )
    )
    return 0 if report["ok"] else 1
