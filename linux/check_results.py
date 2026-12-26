#!/usr/bin/python3
"""Recheck raw evidence using only Python's standard library."""

import argparse
import bisect
import csv
import json
import xml.etree.ElementTree as ET
from pathlib import Path


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify(path):
    data = json.loads((path / "report.json").read_text())
    check(data["mode"] == "test" and data["ok"] is True, "not a completed run")
    ref = data["reference"]
    graphics = data["graphics"]
    fg = ref["foreground"]
    check(
        ref["server_pid"] != graphics["server_pid"] and ref["display"] != graphics["display"],
        "isolation",
    )
    check(ref["layout"]["editor_fully_covered"], "layout")
    with (path / "input.csv").open() as csvfile:
        rows = list(csv.DictReader(csvfile))
    check(len(rows) == fg["samples"] and len(rows) > 0 and len(rows) % 26 == 0, "key count")
    sent = [int(row["sent_ns"]) for row in rows]
    gaps = [b - a for a, b in zip(sent, sent[1:])]
    check(min(gaps) > 0 and round(max(gaps) / 1e6, 2) == fg["max_send_interval_ms"], "key timing")
    check(all(int(r["focus"]) == fg["focus"] for r in rows), "focus mismatch")
    check(
        fg["focus_out"] == fg["unexpected_pointer_motion"] == fg["active_changes"] == 0,
        "motion or focus event",
    )
    x, y = fg["pointer_start"]
    moving = fg["planned_moves"] > 0
    check(fg["planned_moves"] == ((len(rows) - 1) // 13 if moving else 0), "move count")
    for i, r in enumerate(rows):
        wanted = (x - 105 if moving and (i // 13) % 2 == 1 else x, y)
        check((int(r["mouse_x"]), int(r["mouse_y"])) == wanted, "pointer sample")
    chars = "".join("\n" if r["character"] == "Return" else r["character"] for r in rows)
    check(
        chars == "".join(f"user {n + 1:04d} typing normally\n" for n in range(len(rows) // 26)),
        "sequence",
    )
    marker = b"clipboard check 7319\n"
    check(
        (path / "expected.txt").read_bytes()
        == (path / "foreground.txt").read_bytes()
        == marker + chars.encode() + marker,
        "foreground and clipboard",
    )
    check(
        (path / "document.txt").read_bytes() == "WinBack Linux\n后台写入测试 2026\n".encode(),
        "background",
    )
    check(
        (path / "Project" / "ORDERS" / "batch-2026").is_dir()
        and (path / "thunar-after.png").is_file(),
        "folder evidence",
    )
    rects = ET.parse(path / "drawing.svg").findall(".//{http://www.w3.org/2000/svg}rect")
    check(
        len(rects) == 1 and all(float(rects[0].get(k)) > 25 for k in ("width", "height")), "drawing"
    )
    calc = ref["apps"][1]
    check(
        calc["result"] == "703"
        and calc["ocr_confirmed"]
        and [s["readback"] for s in calc["steps"]] == ["3", "37", "37×", "37×1", "37×19", "703"],
        "calculator",
    )
    apps = ref["apps"] + graphics["apps"]
    check(
        [a["name"] for a in apps] == ["Mousepad", "MATE Calculator", "Thunar", "Inkscape"], "apps"
    )
    for task in apps:
        check(
            task["concurrent_keys"]
            == sum(task["start_ns"] < ts < task["end_ns"] for ts in sent)
            > 0,
            "overlap",
        )
        for step in task["steps"]:
            ts = step["time_ns"]
            i = bisect.bisect_left(sent, ts)
            check(0 < i < len(sent) and task["start_ns"] <= ts <= task["end_ns"], "action timing")
            check(
                round((sent[i] - sent[i - 1]) / 1e6, 2) == step["surrounding_keys_ms"], "action gap"
            )
    check(sum(len(a["steps"]) for a in apps) == 14, "action count")
    print(
        f"{path.name}: OK, {len(rows)} keys, {fg['planned_moves']} pointer moves, 14 action timestamps"
    )
    return data


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("result", type=Path, nargs="+")
    for directory in cli.parse_args().result:
        verify(directory)
