#!/usr/bin/python3
"""Idle control. Use the same private reference display, typist and layout, without GUI jobs."""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Timer

from winback.runner import environment


def measure(out):
    from winback import bench, jobs
    from winback.desktop import session

    with session() as d:
        for schema, key in [
            ("org.gnome.desktop.interface", "toolkit-accessibility"),
            ("org.xfce.mousepad.preferences.window", "toolbar-visible"),
        ]:
            subprocess.run(["gsettings", "set", schema, key, "true"], check=True, timeout=5)
        calc = jobs.calculator(d)
        bench.place(calc.window, x=20, y=60)
        edit = jobs.editor(d, out)
        bench.place(edit.window, x=600, y=120, width=510, height=380)
        path = out / "foreground.txt"
        path.write_bytes(bench.MARKER)
        front = d.launch(["mousepad", "--disable-server", str(path)], path.name)
        bench.place(front, x=540, y=55, width=650, height=570)
        front.move(310, 260)
        time.sleep(0.22)
        for key in ("a", "c", "End"):
            front.chord("Control_L", key)
            time.sleep(0.12)
        stop = Event()
        timer = Timer(12.0, stop.set)
        timer.start()
        try:
            stats = bench.type_stream(front, out, Event(), stop, False)
        finally:
            timer.cancel()
    (out / "report.json").write_text(
        json.dumps(dict(ok=True, mode="idle", foreground=stats), indent=2) + "\n"
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = cli.parse_args()
    out = args.out.resolve()
    if args.worker:
        measure(out)
    else:
        out.mkdir(mode=0o700, parents=True, exist_ok=False)
        with (
            TemporaryDirectory(dir="/tmp", prefix="wb-idle-") as tmp,
            (out / "control.log").open("x") as log,
        ):
            cmd = [
                "xvfb-run",
                "-a",
                "-n",
                "245",
                "-s",
                "-screen 0 1280x900x24 -nolisten tcp",
                "dbus-run-session",
                "--",
                sys.executable,
                str(Path(__file__).resolve()),
                "--worker",
                "--out",
                str(out),
            ]
            subprocess.run(
                cmd,
                env=environment(Path(tmp)),
                stdout=log,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                check=True,
            )
        print(out / "report.json")
