"""Replay the portable evidence from the interactive stdio client and typing monitor."""

import argparse
import bisect
import hashlib
import json
import shutil
import statistics
from pathlib import Path

from verify_live import check, load, verify_front

EXPECTED = {
    "l3afpad": ("set", ["WinBack 7319\n第一行", "WinBack 7319\n第一行\nsecond edit"], []),
    "xfce4-settings-manager": ("set", ["Keyboard", ""], ["search.png"]),
    "gtk3-icon-browser": ("select", ["Symbolic", "Normal"], ["icons.png"]),
    "xfce4-accessibility-settings": ("select", ["Sticky Keys", "Mouse"], ["keyboard.png"]),
    "fltk-options": (
        "point",
        ["PRINTER", "OPTION_DND_TEXT"],
        ["options-before.png", "options-print.png", "options-drag.png"],
    ),
}
REFUSALS = {
    "unregistered executable",
    "caller display",
    "diagnostic alias",
    "second live target",
    "unauthorized preview",
    "foreground override",
    "spent ticket",
    "stale control",
    "closed session",
    "disabled button",
    "foreign control",
    "already selected",
    "duplicate label",
    "duplicate OCR",
    "outside window",
    "stale frame",
}


def verify(root, export=None):
    front, jobs = root / "front", root / "jobs"
    client = load(jobs / "client.json")
    report, times, gaps = verify_front(front, client)
    stats = report["foreground"]
    check(
        set(client["checks"]) == REFUSALS and len(client["checks"]) == len(REFUSALS), "refusal list"
    )
    check([j["program"] for j in client["jobs"]] == list(EXPECTED), "unexpected applications")
    files = [
        front / key
        for key in ("foreground.png", "expected.txt", "foreground.txt", "input.csv", "report.json")
    ]
    files.append(jobs / "client.json")
    last = report["start_ns"]
    action_gaps = []
    workers = set()
    for job in client["jobs"]:
        first, expected, images = EXPECTED[job["program"]]
        semantic = first != "point"
        check(job["atspi"] is semantic and (not semantic or job["visible"] > 0), "unexpected tree")
        check(
            job["server_pid"] != report["server_pid"]
            and job["display"] != report["display"]
            and job["pid"] != stats["pid"]
            and job["window"] > 0,
            "shared desktop",
        )
        workers.add(job["server_pid"])
        check(last < job["start_ns"] < job["end_ns"] < report["end_ns"], "overlap or timing")
        check(set(job["images"]) == set(images), "missing screenshot")
        for name in images:
            file = jobs / name
            check(
                file.read_bytes().startswith(b"\x89PNG")
                and hashlib.sha256(file.read_bytes()).hexdigest() == job["images"][name],
                "image mismatch",
            )
            files.append(file)
        check(len(job["steps"]) == len(job["observations"]) == 2, "incomplete workflow")
        prev = job["start_ns"]
        for index, (step, obs, wanted) in enumerate(
            zip(job["steps"], job["observations"], expected)
        ):
            route = "AT-SPI" if semantic else ("XTEST", "OCR + XTEST")[index]
            operation = first if semantic or not index else "click"
            requested = "click" if first == "select" and not index else operation
            check(
                step["route"] == route and step["op"] == requested and step["action"] == operation,
                "unexpected operation",
            )
            check(
                prev
                < step["start_ns"]
                < step["execution_ns"]
                <= step["time_ns"]
                <= step["end_ns"]
                < obs["time_ns"]
                < job["end_ns"],
                "observation order",
            )
            check(any(step["start_ns"] < t < obs["time_ns"] for t in times), "no overlapping input")
            i = bisect.bisect_left(times, step["time_ns"])
            check(0 < i < len(times), "unbracketed input")
            action_gaps.append(gaps[i - 1])
            check(step["verified"] is semantic, "invalid verification claim")
            check(obs["text" if first == "set" else "found"] == wanted, "readback")
            if semantic:
                control = step["control"]
                check(
                    control["visible"] and control["enabled"] and first in control["actions"],
                    "ineligible control",
                )
            else:
                ev = step["evidence"]
                check(
                    ev["xtest"]
                    and ev["private_display"] == job["display"]
                    and ev["focused_window"] == job["window"],
                    "misdirected pointer",
                )
                if index:
                    check(
                        step["target"] == "Drag" and 75 <= step["confidence"] <= 100, "OCR evidence"
                    )
            prev = obs["time_ns"]
        last = job["end_ns"]
    check(len(workers) == len(EXPECTED), "expected a new display server per application")
    if export:
        for file in files:
            dest = export / file.relative_to(root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, dest)
    return dict(
        mode="moving" if report["moving"] else "stationary",
        seconds=stats["elapsed_seconds"],
        samples=len(times),
        concurrent_keys=report["concurrent_keys"],
        moves=stats["planned_moves"],
        actions=len(action_gaps),
        refusals=len(REFUSALS),
        median_ms=round(statistics.median(gaps), 2),
        maximum_ms=round(max(gaps), 2),
        longest_gap_around_step_ms=round(max(action_gaps), 2),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument(
        "--export", type=Path, help="new directory for portable, synthetic evidence"
    )
    args = parser.parse_args()
    if args.export:
        args.export.mkdir(parents=True, exist_ok=False)
    print(json.dumps(verify(args.run, args.export)))
