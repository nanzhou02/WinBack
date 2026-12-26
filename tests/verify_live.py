"""Verify timing and artifacts for a fresh front/ + jobs/ run or the checked-in extracts."""

import argparse
import bisect
import csv
import json
import math
import shutil
import statistics
import xml.etree.ElementTree as ET
from pathlib import Path

APPS = ("mousepad", "mate-calc", "thunar", "inkscape")
ROUTES = ("AT-SPI", "AT-SPI", "OCR + XTEST", "XTEST")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify_front(front, client):
    report = load(front / "report.json")
    stats = report["foreground"]
    check(
        report["ok"]
        and report["command_exit"] == 0
        and report["display"] == client["client_display"],
        "command or inherited display mismatch",
    )
    check(
        stats["exact"]
        and stats["clipboard_paste_exact"]
        and stats["focus_out"]
        == stats["unexpected_pointer_motion"]
        == stats["active_changes"]
        == 0,
        "foreground guard failure",
    )
    with (front / "input.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    times = [int(r["sent_ns"]) for r in rows]
    check(
        len(rows) == stats["samples"] and len(rows) > 0 and len(rows) % 26 == 0, "bad sample count"
    )
    count = sum(report["start_ns"] < t < report["end_ns"] for t in times)
    check(count == report["concurrent_keys"] and count > 0, "no overlapping input")
    x, y = stats["pointer_start"]
    for i, row in enumerate(rows):
        pos = (x - 105 if report["moving"] and (i // 13) % 2 else x, y)
        check(
            stats["focus"] == int(row["focus"])
            and pos == (int(row["mouse_x"]), int(row["mouse_y"])),
            "unexpected foreground state",
        )
    check(
        stats["planned_moves"] == ((len(rows) - 1) // 13 if report["moving"] else 0),
        "pointer count",
    )
    entered = "".join("\n" if r["character"] == "Return" else r["character"] for r in rows)
    check(
        entered == "".join(f"user {n + 1:04d} typing normally\n" for n in range(len(rows) // 26)),
        "input sequence",
    )
    marker = b"clipboard check 7319\n"
    check(
        (front / "foreground.txt").read_bytes()
        == (front / "expected.txt").read_bytes()
        == marker + entered.encode() + marker,
        "saved text and paste",
    )
    gaps = [(b - a) / 1e6 for a, b in zip(times, times[1:])]
    check(min(gaps) > 0 and round(max(gaps), 2) == stats["max_send_interval_ms"], "timing")
    return report, times, gaps


def verify(root, export=None):
    front, jobs = root / "front", root / "jobs"
    client = load(jobs / "client.json")
    report, times, gaps = verify_front(front, client)
    stats = report["foreground"]
    checks = {
        "foreground override",
        "unauthorized program",
        "caller-selected display",
        "path traversal",
        "unissued ticket",
        "disabled Save refused",
        "cancelled ticket",
    } | {"spent ticket " + app for app in APPS}
    check(set(client["checks"]) == checks, "negative checks incomplete")
    check([j["app"] for j in client["jobs"]] == list(APPS), "application list")
    step_gaps = []
    for job, route in zip(client["jobs"], ROUTES):
        check(
            job["verified"]
            and job["display"] != report["display"]
            and job["server_pid"] != report["server_pid"],
            "isolation",
        )
        check(
            report["start_ns"]
            < job["start_ns"]
            < job["execution_ns"]
            < job["end_ns"]
            < report["end_ns"],
            "job timing",
        )
        check(job["route"] == job["steps"][0]["route"] == route, "preflight method changed")
        check(
            any(job["execution_ns"] < t < job["end_ns"] for t in times),
            "no concurrent typing during job",
        )
        for step in job["steps"]:
            t = step["time_ns"]
            i = bisect.bisect_left(times, t)
            check(
                0 < i < len(times)
                and job["execution_ns"] <= t <= job["end_ns"]
                and step["evidence"],
                "unbracketed step",
            )
            if "XTEST" in step["route"]:
                check(
                    step["evidence"]["private_display"] == job["display"],
                    "wrong pointer destination",
                )
            step_gaps.append(gaps[i - 1])
    check(len(step_gaps) == 14, "incomplete workload")
    check(
        [s["readback"] for s in client["jobs"][1]["steps"]]
        == ["3", "37", "37×", "37×1", "37×19", "703"],
        "calculation",
    )
    files = [
        front / name
        for name in ("input.csv", "foreground.txt", "expected.txt", "report.json", "foreground.png")
    ]
    files.append(jobs / "client.json")
    for job, names in zip(
        client["jobs"],
        [
            ["document.txt"],
            ["calculator.png"],
            ["thunar-after.png"],
            ["drawing.svg", "inkscape-after.png"],
        ],
    ):
        directory = jobs / job["app"]
        if not directory.exists():
            hits = [
                f.parent for f in jobs.glob("run-*/report.json") if load(f)["pid"] == job["pid"]
            ]
            check(len(hits) == 1, "missing live job report")
            directory = hits[0]
            actual = load(directory / "report.json")
            check(
                actual["steps"] == job["steps"]
                and actual["strict_background"]
                and not actual["foreground_fallback"],
                "worker report",
            )
            if job["app"] == "mate-calc":
                check(actual["ocr_confirmed"], "calculator screenshot verification")
            if job["app"] == "thunar":
                check((directory / "Project/ORDERS/mcp-7319").is_dir(), "new folder")
        if job["app"] == "mousepad":
            check(
                (directory / "document.txt").read_bytes()
                == "WinBack MCP\n后台测试 7319\n".encode(),
                "background edit",
            )
        if job["app"] == "inkscape":
            elements = ET.parse(directory / "drawing.svg").findall(
                ".//{http://www.w3.org/2000/svg}rect"
            )
            check(
                len(elements) == 1
                and all(float(elements[0].get(k)) > 25 for k in ("width", "height")),
                "drawing",
            )
        for name in names:
            file = directory / name
            check(file.stat().st_size > 0, "missing artifact")
            if export:
                dest = export / "jobs" / job["app"]
                dest.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(file, dest / name)
    if export:
        for file in files:
            dest = export / file.relative_to(root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, dest)
    return dict(
        mode="moving" if report["moving"] else "stationary",
        samples=len(times),
        concurrent_keys=report["concurrent_keys"],
        moves=stats["planned_moves"],
        seconds=stats["elapsed_seconds"],
        steps=len(step_gaps),
        refusals=len(checks),
        median_ms=round(statistics.median(gaps), 2),
        p95_ms=round(sorted(gaps)[math.ceil(len(gaps) * 0.95) - 1], 2),
        maximum_ms=round(max(gaps), 2),
        longest_gap_around_step_ms=round(max(step_gaps), 2),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument(
        "--export", type=Path, help="new directory for the small, shareable fixture extract"
    )
    args = parser.parse_args()
    if args.export:
        args.export.mkdir(parents=True, exist_ok=False)
    print(json.dumps(verify(args.run, args.export)))
