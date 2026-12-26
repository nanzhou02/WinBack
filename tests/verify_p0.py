"""Offline P0 regression verifier. No application imports and no model calls."""

import argparse
import bisect
import hashlib
import json
import shutil
import statistics
from pathlib import Path

from verify_live import check, load, verify_front

FILES = (
    "findings.json",
    "stock.md",
    "front/report.json",
    "front/input.csv",
    "front/foreground.txt",
    "front/expected.txt",
    "front/foreground.png",
)
STATES = {
    "noop": "stopped",
    "delayed": "complete",
    "read_only": "complete",
    "switch": "complete",
    "checked_export": "complete",
    "unchecked_export": "needs_review",
    "long_text": "complete",
}


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def verify(root, export=None):
    d = load(root / "findings.json")
    report, times, gaps = verify_front(root / "front", d)
    cases = d["cases"]
    check(set(cases) == set(STATES) and set(d["apps"]) == {"notes", "panel"}, "case inventory")
    # The panel is closed before the editor starts. Xvfb may reuse the free
    # display number, but each worker must have its own server and process.
    check(
        all(a["display"] != report["display"] for a in d["apps"].values())
        and len(
            {report["server_pid"], report["foreground"]["pid"]}
            | {a[k] for a in d["apps"].values() for k in ("server_pid", "pid")}
        )
        == 6,
        "shared display or process",
    )
    task_keys, intervals = 0, []
    previous = report["start_ns"]
    for name, state in STATES.items():
        case = cases[name]
        check(
            case["state"] == state
            and case["actions"] == len(case["steps"])
            and case["maybe_submitted"] == (name == "noop")
            and not case["retry_automatically"],
            "bad outcome " + name,
        )
        check(
            previous < case["start_ns"] < case["end_ns"] < report["end_ns"]
            and any(case["start_ns"] < t < case["end_ns"] for t in times),
            "no overlapping typing " + name,
        )
        previous = case["start_ns"]
        task_keys += sum(case["start_ns"] < t < case["end_ns"] for t in times)
        for action in case["steps"]:
            app = d["apps"][action["app"]]
            check(
                all(action[k] == app[k] for k in ("display", "server_pid", "pid"))
                and app["display"] != report["display"]
                and app["server_pid"] != report["server_pid"],
                "wrong display or process",
            )
            check(
                previous
                < action["start_ns"]
                <= action["execution_ns"]
                <= action["time_ns"]
                <= action["end_ns"]
                < case["end_ns"],
                "out of order submission",
            )
            previous = action["end_ns"]
            i = bisect.bisect_left(times, action["time_ns"])
            check(0 < i < len(times), "submission not surrounded by foreground input")
            intervals.append(gaps[i - 1])
        previous = case["end_ns"]
        if name in ("checked_export", "delayed", "switch"):
            results = case["verification"]["results"]
            check(
                case["verification"]["kind"] == "checks"
                and len(results) == 1
                and results[0]["passed"] is True,
                "unverified result " + name,
            )
    noop = cases["noop"]
    (step,) = noop["steps"]
    check(
        noop["offset"] == 80
        and step["control"]["name"] == "No effect"
        and step["route"] == "AT-SPI"
        and not step["verified"]
        and step["observed_change"] is False,
        "no-op falsely accepted",
    )
    delay = cases["delayed"]
    (step,) = delay["steps"]
    check(
        delay["offset"] == 80
        and 2e9 <= delay["elapsed_ns"] < delay["end_ns"] - delay["start_ns"]
        and delay["end_ns"] - step["time_ns"] >= 2e9
        and step["control"]["name"] == "Refresh"
        and step["condition_met"]
        and step["observed_change"]
        and not delay["read"].get("field")
        and delay["read"]["text"] == "Loaded 17 / 1",
        "missing delayed single-submit result",
    )
    query = cases["read_only"]
    (source,) = query["verification"]["sources"]
    check(
        query["actions"] == 0
        and query["verification"]["kind"] == "readback"
        and source["app"] == "notes"
        and source["excerpt"] == query["read"] == "库存 17 件\n"
        and source["sha256"] == digest(query["read"]),
        "wrong readback",
    )
    switch = cases["switch"]
    check(
        switch["actions"] == 21
        and switch["steps"][0]["command"] == "new_window"
        and len(switch["trace"]) == 20,
        "incorrect number of switches",
    )
    ids = {}
    for i, (row, step) in enumerate(zip(switch["trace"], switch["steps"][1:])):
        check(
            row
            == dict(src=f"w{1 - i % 2}", dst=f"w{i % 2}", value=query["read"] if i % 2 == 0 else "")
            and step["op"] == "switch"
            and step["verified"]
            and step["observed_change"]
            and step["route"] == "private window manager"
            and ids.setdefault(row["src"], step["window"]) == step["window"],
            "incorrect switch or cross-write",
        )
    check(len(set(ids.values())) == 2, "not two windows")
    for case in ("checked_export", "unchecked_export"):
        steps = cases[case]["steps"]
        check(
            [step["op"] for step in steps]
            == ["set"] * (2 if case == "checked_export" else 1)
            + ["command", "set", "click", "collect"]
            and steps[-4]["command"] == "save_as"
            and all(r["modal"] and r["title"] == "Save As" for r in steps[-3:-1])
            and steps[-1]["verified"]
            and steps[-1]["window"] == ids["w1"],
            "missing save transaction",
        )
    right, wrong = cases["checked_export"], cases["unchecked_export"]
    expected = "总计 17 件\n"
    check(
        right["blocked_text"] == wrong["actual"] == "总计 71 件\n"
        and "failed before export" in right["rejection"]
        and (root / "stock.md").read_bytes() == expected.encode()
        and right["sha256"] == right["steps"][-1]["sha256"] == digest(expected),
        "wrong inventory accepted",
    )
    check(
        wrong["verification"]["kind"] == "needs_review"
        and wrong["steps"][-1]["sha256"] == digest(wrong["actual"])
        and "17" in wrong["claim"]
        and wrong["claim"] not in wrong["summary"],
        "unverified file reported as verified",
    )
    long = cases["long_text"]
    check(
        long["chunks"] == [10000, 1]
        and long["actions"] == 0
        and long["sha256"]
        == long["verification"]["sources"][0]["sha256"]
        == digest("中" * 10000 + "\n"),
        "lost text page",
    )
    if export:
        export.mkdir(parents=True, exist_ok=False)
        for name in FILES:
            check(not (root / name).is_symlink(), "unexpected link")
            (export / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / name, export / name)
    return dict(
        moving=report["moving"],
        concurrent_keys=report["concurrent_keys"],
        task_keys=task_keys,
        samples=len(times),
        moves=report["foreground"]["planned_moves"],
        median_ms=round(statistics.median(gaps), 2),
        max_interval_ms=round(max(gaps), 2),
        max_action_gap_ms=round(max(intervals), 2),
        actions=sum(r["actions"] for r in cases.values()),
        switches=20,
        delay_ms=round(delay["elapsed_ns"] / 1e6, 1),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.run, args.export)))
