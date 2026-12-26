"""Independently check synthetic tasks, decisions, GUI effects, files and foreground input.

This is an offline verifier, never imported by the application or planning client.
It validates consistency of the saved evidence, not the identity of an external model.
"""

import argparse
import bisect
import csv
import hashlib
import io
import json
import math
import re
import shutil
import statistics
from pathlib import Path

from verify_live import check, load, verify_front

PROGRAMS = {
    "source": "l3afpad",
    "numbers": "mate-calc",
    "notes": "mousepad",
    "options": "fltk-options",
    "settings": "xfce4-accessibility-settings",
}
OUTPUTS = {
    "quote": {"notes": "quote.md"},
    "dispatch": {"notes": "dispatch.md", "source": "corrected.csv"},
    "guide": {"notes": "guide.md"},
}
FRONT = ("report.json", "input.csv", "foreground.png", "foreground.txt", "expected.txt")


def single(rows, what):
    check(len(rows) == 1, "expected one " + what)
    return rows[0]


def active(view):
    return single([w for w in view["windows"] if w["active"]], "active window")


def field(view):
    # A calculator can also expose a read-only secondary status line.
    return single(
        [item["text"] for item in view["items"] if "text" in item and item.get("field")],
        "primary editable field",
    )


def evaluations(turns):
    found = []
    for i, turn in enumerate(turns):
        d = turn["decision"]
        if d.get("app") == "numbers" and d.get("target") == "result":
            before = field(turn["observations"]["numbers"])
            after = field(turns[i + 1]["observations"]["numbers"])
            check(
                before != after and before == turns[i - 1]["decision"].get("text"),
                "formula readback",
            )
            found.append((before, after))
    return found


def check_quote(seed, doc, turns):
    a, b = [line.split(",") for line in seed.splitlines()[2:4]]
    subtotal = 0
    for name, number, price in (a, b):
        amount = int(number) * int(price)
        subtotal += amount
        check(f"| {name} | {number} | {price} | {amount} |" in doc, "incorrect quote row")
    discount = subtotal // 10 if subtotal >= 900 else 0
    shipping = 0 if discount else 42
    total = subtotal - discount + shipping
    check("Q-481" in doc and "900" in doc, "missing quote policy")
    for title, value in (
        ("商品合计", subtotal),
        ("折扣金额", discount),
        ("运费", shipping),
        ("最终应付", total),
    ):
        check(
            re.search(rf"\| {title} \| [−-]?{value} \|", doc.replace("*", "")), "bad quote " + title
        )
    check(
        evaluations(turns)
        == [
            (f"{a[1]}*{a[2]}+{b[1]}*{b[2]}", str(subtotal)),
            (f"{subtotal}*9/10" if discount else f"{subtotal}+42", str(total)),
        ],
        "wrong calculator formula/result",
    )
    return {"subtotal": subtotal, "discount": discount, "shipping": shipping, "due": total}


def check_dispatch(seed, docs, turns):
    corrected = seed.replace(",raedy\n", ",ready\n")
    check(corrected == docs["source"] and seed.count(",raedy\n") == 2, "wrong CSV correction")
    doc = docs["notes"]
    quantities = []
    for item in csv.DictReader(io.StringIO(corrected)):
        key, region, units, status = (item[k] for k in ("id", "area", "units", "status"))
        if status == "ready":
            check(f"| {key} | {region} | {units} | ready |" in doc, "wrong dispatch row")
            quantities.append(int(units))
        else:
            check(
                status == "blocked"
                and any(
                    all(s in line for s in (key, region, units, "blocked"))
                    for line in doc.splitlines()
                ),
                "blocked row missing",
            )
    total = sum(quantities)
    boxes = math.ceil(total / 8)
    check(f"可发货 {total} 件" in doc and f"最少需要 {boxes} 箱" in doc, "dispatch totals")
    expected = [("+".join(map(str, quantities)), str(total)), (f"{total}/8", f"{total / 8:g}")]
    check(evaluations(turns) == expected, "wrong ready items or box count")
    for label in ("Replace all at once", "Find and Replace", "OK"):
        turn = single([t for t in turns if t["decision"].get("target") == label], label)
        view = turn["observations"]["source"]
        popup = active(view)
        check(popup["modal"] and popup["parent"] == "w0", "unowned replace popup")
        if label == "OK":
            check(
                ("alert", "Information") in [(c["role"], c["name"]) for c in view["items"]]
                and [c["name"] for c in view["items"] if c["role"] == "label"]
                == ["2 strings replaced"],
                "unexpected replace message",
            )
        else:
            check(
                popup["title"] == "Replace"
                and sorted(c["text"] for c in view["items"] if "text" in c) == ["raedy", "ready"],
                "replace fields",
            )
            box = single(
                [c for c in view["items"] if c["name"] == "Replace all at once"], "checkbox"
            )
            check(box["checked"] == (label == "Find and Replace"), "replace toggle state")
    return {"corrected": 2, "ready": total, "boxes": boxes}


def check_guide(doc, turns, steps):
    expected = {
        "Keyboard": ["Use sticky keys", "Use slow keys", "Use bounce keys"],
        "Mouse": ["Show location of pointer on keypress", "Use mouse emulation"],
    }
    for tab, names in expected.items():
        page = next(
            t["observations"]["settings"]["items"]
            for t in turns
            if any(
                c.get("selected") and c["name"] == tab
                for c in t["observations"]["settings"]["items"]
            )
        )
        for name in names:
            option = single([c for c in page if c["name"] == name], name)
            check(
                option["checked"] is False and f"| {tab} | {name} | 未勾选 |" in doc,
                "wrong setting state",
            )
    check(
        all(
            label in doc
            for label in ("OPTION_DND_TEXT", "Allow dragging Text", "default", "默认开启")
        ),
        "drag information",
    )
    check(
        [
            (s["app"], s["op"], s.get("target") or s.get("control", {}).get("name"))
            for s in steps
            if s["app"] != "notes"
        ]
        == [
            ("settings", "select", "Keyboard"),
            ("settings", "select", "Mouse"),
            ("options", "click", "Drag"),
        ],
        "settings change or wrong tab",
    )
    switches = [i for i, t in enumerate(turns) if t["decision"]["op"] == "switch"]
    check(len(switches) == 2, "expected two window switches")
    i, j = switches

    def notes(n):
        return turns[n]["observations"]["notes"]

    check(
        [active(notes(k))["id"] for k in (i, i + 1, j, j + 1)] == ["w1", "w0", "w0", "w1"],
        "switch targets",
    )
    original = field(notes(i + 1))
    draft = field(notes(i))
    check(
        "OPTION_DND_TEXT" in original
        and all(name in original for group in expected.values() for name in group)
        and draft == field(notes(j + 1))
        and len({original, draft, doc}) == 3,
        "lost original or draft",
    )
    switch_rows = [s for s in steps if s["op"] == "switch"]
    check(
        len({s["window"] for s in switch_rows}) == 2
        and len({s["pid"] for s in switch_rows}) == 1
        and switch_rows[0]["window"] == steps[-1]["window"],
        "wrong edit window",
    )
    return {"switches": 2, "settings_read": 5, "option": "OPTION_DND_TEXT"}


def check_step(step, apps, times, gaps):
    app = apps[step["app"]]
    check(
        all(step[k] == app[k] for k in ("pid", "server_pid", "display")),
        "changed isolation boundary",
    )
    check(
        step["start_ns"] < step["execution_ns"] <= step["time_ns"] <= step["end_ns"],
        "submission timing",
    )
    i = bisect.bisect_left(times, step["time_ns"])
    check(0 < i < len(times), "no surrounding foreground input")
    check(
        step["verified"]
        or step.get("observed_change")
        or step.get("command") == "save_as"
        or (step["modal"] and step["title"] == "Save As"),
        "unconfirmed action",
    )
    if "XTEST" in step["route"]:
        evidence = step["evidence"]
        check(
            evidence["xtest"]
            and evidence["private_display"] == step["display"]
            and evidence["focused_window"] == step["window"],
            "invalid private input",
        )
    else:
        check(
            step["route"] in ("AT-SPI", "private window manager", "verified file"),
            "invalid action route",
        )
    return gaps[i - 1]


def check_turns(task, turns, apps, times, gaps):
    steps = task["steps"]
    check(
        task["state"] == "complete"
        and task["maybe_submitted"] is False
        and task["retry_automatically"] is False
        and task["actions"] == len(steps) > 0,
        "incomplete task",
    )
    check(
        task["turns"] == len(turns) == len(task["history"])
        and turns[0]["decision"]["plan"]
        and turns[-1]["decision"]["op"] == "finish"
        and turns[-1]["decision"]["summary"] == task.get("model_summary", task["summary"]),
        "missing milestones or completion",
    )
    consumed = 0
    intervals = []
    previous = task["start_ns"]
    for index, turn in enumerate(turns):
        d = turn["decision"]
        op = d["op"]
        check(
            not turn["rejection"]
            and set(turn["observations"]) == set(apps)
            and task["history"][index]
            == {k: v for k, v in d.items() if k not in ("text", "summary")},
            "rejected or inconsistent decision",
        )
        check(previous < turn["request_ns"] <= turn["answer_ns"] < task["end_ns"], "decision order")
        previous = turn["answer_ns"]
        if op in ("observe", "finish"):
            continue
        app = d["app"]
        before = turn["observations"][app]
        after = turns[index + 1]["observations"][app]
        size = 4 if op == "save" else 1
        rows = steps[consumed : consumed + size]
        check(
            len(rows) == size
            and rows[0]["title"] == active(before)["title"]
            and all(s["app"] == app for s in rows),
            "wrong app, window or missing action",
        )
        for step in rows:
            check(previous < step["start_ns"], "action before model response")
            intervals.append(check_step(step, apps, times, gaps))
            previous = step["end_ns"]
        check(
            any(turn["answer_ns"] < t < turns[index + 1]["request_ns"] for t in times),
            "no concurrent input during decision execution",
        )
        consumed += size
        if op == "save":
            start, entry, button, collect = rows
            check(
                [r["op"] for r in rows] == ["command", "set", "click", "collect"]
                and start["command"] == "save_as"
                and start["window"] == collect["window"]
                and entry["window"] == button["window"] != start["window"]
                and all(s["modal"] and s["title"] == "Save As" for s in (entry, button))
                and button["control"]["name"] in ("Save", "Save As")
                and collect["verified"]
                and all(collect[k] == task["artifacts"][app][k] for k in ("sha256", "bytes"))
                and field(before) == field(after),
                "invalid Save As transaction",
            )
        elif op == "press":
            check(
                rows[0]["op"] in ("toggle", "click", "select")
                and d["target"] == (rows[0].get("target") or rows[0]["control"]["name"]),
                "wrong control",
            )
        else:
            check(
                op == rows[0]["op"] and d.get("command") == rows[0].get("command"),
                "operation mismatch",
            )
            if op in ("set", "type"):
                item = single([c for c in after["items"] if c["id"] == d["field"]], "edited field")
                check(item["text"] == d["text"], "text readback")
    check(consumed == len(steps), "extra submissions")
    return intervals


def verify(root, export=None):
    jobs, front = root / "jobs", root / "front"
    switching = load(front / "report.json").get("switching") is True
    if switching:
        import verify_switching

        names, verify_input = verify_switching.FRONT, verify_switching.verify_front
    else:
        names, verify_input = FRONT, verify_front
    files = [front / name for name in names]
    files.extend(jobs / name for name in ("scenario.json", "client.json", "decisions.json"))
    spec, client, turns = (load(f) for f in files[-3:])
    report, times, gaps = verify_input(front, client)
    kind = spec["scenario"]
    task, apps = client["task"], client["apps"]
    if "checks" in spec or "verification" in task:
        validation = task.get("verification", {})
        check(
            validation.get("kind") == "checks"
            and spec.get("checks")
            and len(validation["results"]) == len(spec["checks"])
            and all(
                r["passed"] is True
                and r["index"] == i
                and r["app"] == c["app"]
                and r["source"] == c["source"]
                for i, (r, c) in enumerate(zip(validation["results"], spec["checks"]), 1)
            ),
            "declared checks did not pass",
        )
    expected = (
        {"settings", "options", "notes"} if kind == "guide" else {"source", "numbers", "notes"}
    )
    check(
        client["mode"] in ("sampling", "client", "replay", "replay-client")
        and client["protocol"]
        and set(apps) == set(spec["scope"]) == expected
        and report["start_ns"] < task["start_ns"] < task["end_ns"] < report["end_ns"],
        "scope or time bounds",
    )
    check(
        len({report["display"]} | {a["display"] for a in apps.values()}) == 4
        and len(
            {report["server_pid"], report["foreground"]["pid"]}
            | {v[k] for v in apps.values() for k in ("server_pid", "pid")}
        )
        == 8,
        "shared display or process",
    )
    for alias, app in apps.items():
        check(
            app["program"] == PROGRAMS[alias] and app["atspi"] == (alias != "options"), "wrong app"
        )
        check(
            not any(w["modal"] for w in app["final_windows"])
            and sum(w["active"] for w in app["final_windows"]) == 1,
            "unresolved modal or missing active window",
        )
    intervals = check_turns(task, turns, apps, times, gaps)
    images = {k + ".png" for k in apps}
    for i, t in enumerate(turns):
        if t["decision"].get("image"):
            name = f"view-{i + 1:02d}.png"
            check(
                kind == "guide" and client["images"][name] == client["images"]["options.png"],
                "FLTK preview changed",
            )
            images.add(name)
    check(
        set(client["images"]) == images and len(images) == 3 + (kind == "guide"),
        "missing or extra proof images",
    )
    for name in images:
        file = jobs / name
        png = file.read_bytes()
        check(
            png.startswith(b"\x89PNG\r\n\x1a\n")
            and hashlib.sha256(png).hexdigest() == client["images"][name],
            "snapshot mismatch",
        )
        files.append(file)
    docs = {}
    check(set(task["artifacts"]) == set(OUTPUTS[kind]), "wrong exports")
    for alias, name in OUTPUTS[kind].items():
        file = jobs / name
        raw = file.read_bytes()
        check(
            task["artifacts"][alias]
            == {"file": name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            and spec["scope"][alias]["export"] == name,
            "invalid exported file",
        )
        doc = docs[alias] = raw.decode("utf-8")
        final = turns[-1]["observations"][alias]
        check(
            doc.endswith("\n") and doc == field(final) and name in active(final)["title"],
            "file differs from final window",
        )
        files.append(file)
    if kind != "guide":
        check(spec["seed"] == field(turns[0]["observations"]["source"]), "invalid initial input")
    if kind == "quote":
        outcomes = check_quote(spec["seed"], docs["notes"], turns)
    elif kind == "dispatch":
        outcomes = check_dispatch(spec["seed"], docs, turns)
    else:
        outcomes = check_guide(docs["notes"], turns, task["steps"])
    if export:
        export.mkdir(parents=True, exist_ok=False)
        for source in files:
            check(
                not source.is_symlink() and source.resolve().is_relative_to(root.resolve()),
                "unexpected source link",
            )
            dest = export / source.relative_to(root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
    stats = report["foreground"]
    return dict(
        scenario=kind,
        mode=client["mode"],
        moving=report["moving"],
        outcomes=outcomes,
        turns=len(turns),
        actions=task["actions"],
        seconds=stats["elapsed_seconds"],
        samples=len(times),
        concurrent_keys=report["concurrent_keys"],
        task_keys=sum(task["start_ns"] < t < task["end_ns"] for t in times),
        moves=stats["planned_moves"],
        **(
            dict(
                switches=stats["planned_switches"],
                concurrent_switches=report["concurrent_switches"],
                pastes=stats["verified_pastes"],
            )
            if switching
            else {}
        ),
        median_ms=round(statistics.median(gaps), 2),
        maximum_ms=round(max(gaps), 2),
        max_action_gap_ms=round(max(intervals), 2),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--export", type=Path, help="new directory for synthetic, portable records")
    args = parser.parse_args()
    print(json.dumps(verify(args.run, args.export), ensure_ascii=False))
