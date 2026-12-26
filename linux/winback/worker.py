"""Invoked by launcher only, inside a disposable display and D-Bus session."""

import json
import subprocess
import sys
from pathlib import Path

from . import bench, jobs
from .desktop import require, session


def execute(desk, out, job):
    op = job["op"]
    if op == "probe":
        from . import capabilities
        from .adapter import Target

        require(desk.read_only, "missing probe isolation")
        if "probe_binary" in job:
            w = desk.launch([job["probe_binary"]], needs_input=False)
            evidence = capabilities.inspect_target(Target(w), job["label"], out=out)
            evidence["app"] = job["app"]
            return evidence
        return capabilities.probe(desk, out, job["app"], job["label"])
    require(not desk.read_only, "probe cannot execute tasks")
    if op == "write":
        return jobs.write(jobs.editor(desk, out), out, job["text"])
    if op == "multiply":
        calculator = jobs.calculator(desk)
        # Keep buttons clear of the default pointer so no tooltip covers the screenshot.
        bench.place(calculator.window, x=20, y=60)
        return jobs.multiply(calculator, out, job["a"], job["b"])
    if op == "folder":
        return jobs.folder(desk, out, job["name"], expected_route=job.get("expected_route"))
    if op == "rectangle":
        return jobs.rectangle(desk, out, job["end"])
    raise ValueError("unsupported job")


def main():
    mode = sys.argv[1]
    out, signals = map(Path, sys.argv[2:])
    require(Path.home().parent == signals / mode, "not in a fresh worker home")
    with session() as d:
        job = json.loads((signals / "job.json").read_text()) if mode == "job" else None
        if mode == "reference" or job and (job["op"] == "write" or job.get("app") == "mousepad"):
            for schema, key in [
                ("org.gnome.desktop.interface", "toolkit-accessibility"),
                ("org.xfce.mousepad.preferences.window", "toolbar-visible"),
            ]:
                subprocess.run(["gsettings", "set", schema, key, "true"], check=True, timeout=5)
        if mode == "reference":
            result = bench.reference(d, out, signals)
        elif mode == "graphics":
            result = bench.graphics(d, out)
        else:
            result = execute(d, out, job)
        d.assert_private()
        result.update(
            display=d.name, server_pid=d.server, strict_background=True, foreground_fallback=False
        )
    (signals / (mode + ".json")).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
