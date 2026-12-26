"""Recheck the recorded Linux Codex trials, including foreground input and saved bytes.

No GUI, network, credentials or model are needed. This checks consistency and
overlap, not the authenticity of a machine or the origin of human/AI decisions.
"""

import argparse
import hashlib
import json
import re
from pathlib import Path

import verify_live
import verify_switching
from verify_live import check, load

ROOT = Path(__file__).resolve().parent
SKILL = ROOT.parent / ".agents/skills/winback/SKILL.md"
SCENARIOS = {
    "allocation": ({"incoming", "calculator", "report"}, 5, "replenishment.md"),
    "settings": ({"keyboard", "appearance", "report"}, 8, "input-display.md"),
    "order": ({"orders", "calculator", "draft"}, 6, None),
}


def handoffs(root):
    """The two pre-fix failures and a successful foreground-only control are separate."""
    old = load(root / "before.json")
    check(not old["initial"]["ok"] and not old["no_winback"]["ok"], "missing failed controls")
    check(
        "winback_execute" not in old["initial_mcp"]
        and "unexpected input focus" in old["no_winback"]["error"]
        and old["read_only_goal"]["state"] == "stopped"
        and old["read_only_goal"]["actions"] == 0,
        "unexpected early submission",
    )
    front = root / "front"
    client = {"client_display": load(front / "report.json")["display"], "apps": {}}
    report = verify_switching.verify_front(front, client)[0]
    gui = root / "gtk"
    stats = verify_live.verify_front(gui, {"client_display": load(gui / "report.json")["display"]})[
        0
    ]
    log = (gui / "unittest.txt").read_text(encoding="utf-8")
    check(stats["moving"] and "Ran 2 tests" in log and log.strip().endswith("OK"), "GTK controls")
    return report["foreground"]["verified_pastes"]


def results(name, raw, data):
    if name == "allocation":
        rows = data["single"]["expect"]["equals"].splitlines()
        check("W-731" in rows[0] and len(rows) == 6, "missing allocation source")
        goods = 0
        formula = []
        for line in rows[2:]:
            code, stock, minimum, size, rate, status = line.split(",")
            stock, minimum, size, rate = map(int, (stock, minimum, size, rate))
            gap = max(0, minimum - stock)
            boxes = (gap + size - 1) // size if status == "正常" else 0
            subtotal = boxes * rate
            goods += subtotal
            if boxes:
                formula.append(f"{boxes}*{rate}")
            cells = (code, stock, minimum, gap, boxes, stock + boxes * size, subtotal)
            check("| " + " | ".join(map(str, cells)) + " |" in raw, "wrong stock row")
        amount = goods + 26
        check(
            data["calculator"] == ["", "+".join([*formula, "26"])] + [str(amount)] * 3,
            "calculator result inconsistent with stock",
        )
        check(f"总额 {amount} 元" in raw and "冻结" in raw, "bad purchase report")
    elif name == "settings":
        original = data["settings"]
        for entry in data["scope"]:
            if entry["app"] in original:
                check(
                    entry.get("read") and not entry.get("edit") and not entry.get("targets"),
                    "settings must be read only",
                )
        for spec in data["checks"]:
            if spec["app"] not in original:
                continue
            matches = [
                i
                for i in original[spec["app"]]
                if all(i.get(k) == spec[k] for k in ("name", "role") if k in spec)
            ]
            check(len(matches) == 1, "setting missing or ambiguous")
            for key in ("selected", "checked", "equals"):
                if key in spec:
                    check(
                        matches[0]["text" if key == "equals" else key] == spec[key],
                        "incorrect setting",
                    )
        check(
            all(
                label in raw
                for label in ("96 DPI", "按键重复", "Sans Regular", "Monospace Regular", "未勾选")
            ),
            "settings document",
        )
    else:
        check(
            data["open_controls"] == ["Order", "Status", "Details", "Lookup", "Send"]
            and set(data["orders"]) == {"Order", "Details"},
            "field limits",
        )
        match = re.fullmatch(
            r"(R\d+) \| units=(\d+) \| unit_price=(\d+) \| freight=(\d+)", data["orders"]["Details"]
        )
        check(match and match[1] == data["orders"]["Order"], "order mismatch")
        units, price, shipping = map(int, match.groups()[1:])
        subtotal = units * price
        total = subtotal + shipping
        check(
            data["calculator"]
            == [
                "",
                f"{units}*{price}",
                str(subtotal),
                f"{subtotal}+{shipping}",
                str(total),
                str(total),
            ],
            "order arithmetic",
        )
        check(
            all(
                s in data["draft_readback"]
                for s in (
                    match[1],
                    f"{units} 件",
                    f"{price} 元",
                    f"货款 {subtotal} 元",
                    f"运费 {shipping} 元",
                    f"合计 {total} 元",
                    "未发送",
                )
            ),
            "bad draft",
        )
        denied = data["denied"]
        check(
            denied["target"] == "Send"
            and denied["status_after"] == "Ready"
            and "blocked" in denied["reason"],
            "no evidence that Send was blocked",
        )
    for spec in data["checks"]:
        if spec["source"] == "export":
            check(spec["contains"] in raw, "missing export string")
        elif spec["app"] == "calculator":
            check(spec["equals"] == data["calculator"][-1], "changed calculation check")
        elif spec["app"] == "incoming":
            check(spec["equals"] == data["single"]["expect"]["equals"], "changed inventory")
        elif spec["app"] == "orders":
            check(spec["equals"] == data["orders"][spec["name"]], "changed order details")
        elif spec["app"] == "draft":
            check(spec["contains"] in data["draft_readback"], "changed draft check")


def trial(name, root):
    apps, count, filename = SCENARIOS[name]
    client = load(root / "jobs/client.json")
    data = load(root / "jobs/observed.json")
    skill = client["skill"]
    check(
        skill["name"] == "winback"
        and skill["scope"] == "repo"
        and skill["enabled"]
        and skill["sha256"] == hashlib.sha256(SKILL.read_bytes()).hexdigest(),
        "Skill differs from tested repository version",
    )
    check(
        client["version"] == "0.6.0"
        and client["cli"].startswith("winback-lab/")
        and data["mode"] == "client"
        and data["plan"],
        "wrong driver or version",
    )
    check(
        set(client["apps"]) == {i["app"] for i in data["scope"]} == apps
        and data["readiness"] == {a: "available_to_open" for a in apps},
        "session registration",
    )
    moving = name == "settings"
    front = verify_live if moving else verify_switching
    report, times, _ = front.verify_front(root / "front", client)
    fg = report["foreground"]
    check(report["moving"] == moving, "unexpected input mode")
    ids = [report["server_pid"], fg["pid"]]
    if not moving:
        ids.append(fg["other_pid"])
    displays = [report["display"]]
    for target in client["apps"].values():
        ids.extend([target["pid"], target["server_pid"]])
        displays.append(target["display"])
    check(
        len(ids) == len(set(ids)) and len(displays) == len(set(displays)), "shared process/display"
    )
    events = client["events"]
    check(
        events[0]["tool"] == events[-1]["tool"] == "winback_status"
        and events[0]["sessions"] == events[-1]["sessions"] == 0,
        "session cleanup",
    )
    previous = report["start_ns"]
    active_input = 0
    for event in events:
        check(
            previous <= event["start_ns"] < event["end_ns"] <= report["end_ns"],
            "invalid client event timeline",
        )
        previous = event["end_ns"]
        if event["tool"] in ("winback_execute", "winback_goal", "winback_advance"):
            overlap = sum(event["start_ns"] < t < event["end_ns"] for t in times)
            check(overlap > 0, "no input during tool call")
            active_input += overlap
        check(not event.get("maybe_submitted"), "uncertain event")

    def find(tool):
        return [e for e in events if e["tool"] == "winback_" + tool]

    check(len(find("open")) == len(find("close")) == 3, "session count")
    (single,) = find("execute")
    (goal,) = find("goal")
    advances = find("advance")
    done = advances[-1]
    check(
        single["outcome"] == "verified"
        and single["submitted"]
        and single["verified"]
        and single["verification"]["passed"]
        and single["result"]["route"] == "AT-SPI"
        and single["result"]["op"] == data["single"]["op"]
        and single["verification"]["source"] == data["single"]["expect"]["source"]
        and single["start_ns"]
        <= single["result"]["time_ns"]
        <= single["end_ns"]
        < goal["start_ns"],
        "single verification",
    )
    check(
        goal["state"] == "waiting"
        and done["state"] == "complete"
        and done["decision"]["op"] == "finish"
        and done["turns"] == len(advances)
        and not done["maybe_submitted"],
        "task state",
    )
    skipped = [e for e in find("plan") if e.get("outcome") == "already_satisfied"]
    check(
        len(skipped) == (0 if moving else 1) and all(not e["submitted"] for e in skipped),
        "no-op verification",
    )
    failures = [e for e in events if not e["ok"]]
    if name == "order":
        check(
            len(failures) == 1
            and failures[0]["tool"] == "winback_plan"
            and failures[0]["outcome"] == "not_submitted"
            and failures[0]["start_ns"] > done["end_ns"]
            and single["end_ns"] - single["result"]["time_ns"] >= 600_000_000,
            "delayed effect or simulated Send",
        )
        check(set(data["protections"]["field_limits"]) == apps, "field policy missing")
        check(
            not any(
                needle in json.dumps([client, data])
                for needle in ("555-0199", "Phone", "Hidden note", "Internal contact")
            ),
            "canary disclosed",
        )
    else:
        check(not failures, "unexpected MCP refusal")
    passed = done["verification"]["results"]
    check(len(passed) == len(data["checks"]) == count, "wrong check count")
    for declared, observed in zip(data["checks"], passed):
        check(
            observed["passed"]
            and observed["app"] == declared["app"]
            and observed["source"] == declared["source"]
            and observed["test"] in declared,
            "failed or inconsistent check",
        )
    steps = done["steps"]
    check(len(steps) == done["actions"] and len(steps) > 0, "missing task actions")
    previous = goal["start_ns"]
    for step in [single["result"], *steps]:
        check(
            all(step[k] == v for k, v in client["apps"][step["app"]].items()),
            "action outside authorized private display",
        )
    for step in steps:
        check(
            previous
            <= step["start_ns"]
            <= step["execution_ns"]
            <= step["time_ns"]
            <= step["end_ns"]
            <= done["end_ns"],
            "invalid task timeline",
        )
        check(
            any(
                a["start_ns"] <= step["start_ns"] and step["end_ns"] <= a["end_ns"]
                for a in advances
            ),
            "unattributed operation",
        )
        previous = step["end_ns"]
        if step["app"] == "calculator" and step["op"] == "click":
            check(
                step["condition_met"] and step["control"]["name"] == "result", "missing calculation"
            )
        if step["op"] == "set":
            check(step["verified"], "unverified field write")
    expected = {
        "allocation": ["set", "click"],
        "settings": [],
        "order": ["set", "click", "set", "click"],
    }[name]
    actual = [(s["app"], s["op"]) for s in steps]
    pattern = [("calculator", op) for op in expected]
    if filename:
        pattern.extend(("report", op) for op in ("set", "command", "set", "click", "collect"))
        check(steps[-3]["modal"] and steps[-2]["modal"] and steps[-1]["verified"], "file dialog")
        raw = (root / "jobs" / filename).read_bytes()
        (artifact,) = done["artifacts"]
        check(
            artifact["file"] == filename
            and len(raw) == artifact["bytes"] == steps[-1]["bytes"]
            and hashlib.sha256(raw).hexdigest()
            == data["document_readback_sha256"]
            == steps[-1]["sha256"]
            == artifact["sha256"],
            "file hash or readback mismatch",
        )
    else:
        raw = b""
        pattern.append(("draft", "set"))
        check(not done["artifacts"], "unexpected export")
    check(actual == pattern, "unexpected action sequence")
    results(name, raw.decode(), data)
    return dict(
        calls=len(events),
        checks=count,
        concurrent_keys=report["concurrent_keys"],
        keys_inside_calls=active_input,
        switches=fg.get("verified_pastes", 0),
        moves=fg["planned_moves"],
        actions=len(steps) + 1,
    )


def verify(base):
    report = {name: trial(name, base / ("codex-" + name)) for name in SCENARIOS}
    return dict(trials=report, control_pastes=handoffs(base / "codex-controls"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", nargs="?", type=Path, default=ROOT / "evidence")
    print(json.dumps(verify(parser.parse_args().evidence), indent=2))
