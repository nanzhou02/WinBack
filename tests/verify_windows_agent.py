"""Offline verification of the recorded Codex Windows Skill runs.

Does not open an application or connect to GitHub. These checks cover the
data's internal consistency, not the identity of the person or agent choosing.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

from verify_windows import PACKAGES
from windows_lab.checks import OFFICE, WEIXIN_PROVIDER, check_foreground, require, source_digest

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "tests/evidence/windows-agent"
SKILL = ROOT / ".agents/skills/winback"
WX = "wechat-click"
ENTRY = "WB-17-中文"
RECEIPT = f"Confirmed {ENTRY} #1"
SETTINGS = "Network proxy settings"
STEPS = {
    "chrome": (
        "fill execute apply execute finish",
        "observe observe !plan !plan plan execute observe observe observe plan execute observe observe observe plan goal advance",
    ),
    "demo": (
        "number execute review cancel",
        "observe plan execute observe observe plan status cancel status observe observe",
    ),
    WX: ("settings execute back execute", "plan execute observe plan execute observe"),
    **{app: ("view execute", "plan execute observe plan") for app in OFFICE},
}
PROVIDERS = {
    "set": "LegacyIAccessible.SetValue",
    "select": "LegacyIAccessible.Select",
    "click": "LegacyIAccessible.DoDefaultAction",
}
TARGETS = {
    "fill": ("WB entry", "set", dict(source="field", role="text", name="WB entry", equals=ENTRY)),
    "apply": (
        "WB apply",
        "click",
        dict(source="field", role="text", name="WB receipt", equals=RECEIPT),
    ),
    "number": ("记录编号", "set", dict(source="field", automation_id="Query", equals="WB-001")),
    "settings": (
        SETTINGS,
        "click",
        dict(source="control", role="button", name="Back", present=True),
    ),
    "back": ("Back", "click", dict(source="control", role="button", name=SETTINGS, present=True)),
    "view": ("View", "select", dict(source="control", role="page tab", name="View", selected=True)),
}


def windows_source():
    """Match Windows checkout order (case-insensitive paths) on any OS."""
    h = hashlib.sha256(source_digest().encode())
    files = [
        ROOT / f
        for f in (
            "tests/codex_live.py",
            "winback_connect.py",
            "winback_confirm.py",
            "winback_mcp.py",
            "requirements-mcp.txt",
        )
    ]
    for p in files + sorted(SKILL.rglob("*"), key=PureWindowsPath):
        if p.is_file():
            h.update(p.relative_to(ROOT).as_posix().encode() + b"\0")
            h.update(hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).digest())
    return h.hexdigest()


def monitor(row):
    f = row["foreground"]
    check_foreground(f, True)
    require(
        f["wrong_clicks"] == 0
        and 0 < f["task_clicks"] < f["click_attempts"] == f["click_down"] == f["click_up"],
        "foreground mouse mismatch",
    )
    last = [0] * 4
    limits = [f[k] for k in ("key_events", "samples", "switches", "click_up")]
    tools, executions = [], []
    for i, e in enumerate(row["events"]):
        require(type(e["ok"]) is bool, "untyped tool status")
        tools.append(("" if e["ok"] else "!") + e["tool"])
        for point in (e["before"], e["after"]):
            require(
                len(point) == 4
                and all(type(x) is int and a <= x <= b for a, x, b in zip(last, point, limits)),
                "invalid or nonmonotone foreground sample",
            )
            last = point
        if e["tool"] == "execute":
            executions.append(i)
            require(
                all(a < b for a, b in zip(e["before"], e["after"])),
                "no concurrent typing, sampling, switching or clicking",
            )
    choices, body = STEPS[row["app"]]
    require(
        tools == ("status status probe open " + body + " close status").split(),
        "missing, duplicated or unexpected MCP calls",
    )
    require(choices.split() == [d["choice"] for d in row["decisions"]], "unexpected decision")
    require(executions == [a["call"] for a in row["actions"]], "incorrect execution references")
    require(
        [x["choice"] for x in row["actions"]] == [c for c in choices.split() if c in TARGETS],
        "unaccounted action",
    )
    return f


def checks(row):
    app = row["app"]
    is_wx = app == WX
    require(
        row["empty_panel"] == "panel_closed"
        and row["stage"] == "complete"
        and row["outcome"] == "verified"
        and row["clean_close"] is True
        and row["health"] == row["ready"] == "authorized"
        and row["registration"] == "added"
        and row["limited"] == [app]
        and row["total_controls"] > 0
        and row["tool_count"] == 12
        and row["cli"] == "winback-lab/0.172.0-alpha.2"
        and row["mcp"] == "0.6.0"
        and row["skill"]
        == dict(
            enabled=True,
            scope="repo",
            name="winback",
            sha256=hashlib.sha256((SKILL / "SKILL.md").read_bytes()).hexdigest(),
        ),
        "unexpected setup, Skill, grant or session state",
    )
    require(
        row["denied"] == (["private-write", "send"] if app == "chrome" else []), "denial mismatch"
    )
    for a in row["actions"]:
        name, op, goal = TARGETS[a["choice"]]
        test = next(k for k in ("equals", "present", "selected") if k in goal)
        require(
            a["target"] == name
            and a["op"] == op
            and a["expect"] == goal
            and a["proof"] == dict(passed=True, test=test, source=goal["source"])
            and a["provider"] == (WEIXIN_PROVIDER if is_wx else PROVIDERS[op])
            and a["route"] == ("weixin-button" if is_wx else "uia")
            and a["approval"] is None,
            "wrong provider or unverified effect",
        )
    return monitor(row)


def projections(row):
    app = row["app"]
    views = row["views"]
    require(len(views) == (2 if app in OFFICE else 3), "missing independent observation")
    for controls in views:
        require(
            all(
                c["enabled"] is True
                and set(c) <= {"name", "role", "enabled", "actions", "text", "selected"}
                for c in controls
            ),
            "unexpected projection",
        )
    if app == "chrome":
        require(
            row["skipped"]
            and row["receipt_only"]
            and row["fixture_title"]
            and row["canary_present"],
            "no restricted browser or duplicate check",
        )
        for frame, (entry, receipt) in zip(
            views, [("WB-start", "Waiting"), (ENTRY, "Waiting"), (ENTRY, RECEIPT)]
        ):
            require(
                len(frame) == 4
                and {x["name"]: (x.get("text"), x["actions"]) for x in frame}
                == {
                    "WB entry": (entry, ["read", "set"]),
                    "WB receipt": (receipt, ["read"]),
                    "WB apply": (None, ["click"]),
                    "Send": (None, ["click"]),
                },
                "unapproved field or invalid receipt",
            )
    elif app == "demo":
        require(row["cancelled"] is True, "pending plan not cancelled")
        for frame, text in zip(views, ["", "WB-001", "WB-001"]):
            require(
                len(frame) == 3
                and {x["name"]: x.get("text") for x in frame}
                == {"记录编号": text, "等待查询": None, "查询": None},
                "unconfirmed query ran",
            )
    elif app == WX:
        require(
            row["version"] == "4.2.2.13"
            and [a["page"] for a in row["actions"]] == ["proxy", "login"]
            and [[c["name"] for c in frame] for frame in views]
            == [[SETTINGS], ["Back"], [SETTINGS]],
            "invalid Weixin navigation",
        )
        require(
            all(
                row["user_control"][k] is True
                for k in (
                    "hold",
                    "hold_spent",
                    "hold_unchanged",
                    "take",
                    "take_spent",
                    "native_take",
                    "take_unchanged",
                )
            ),
            "Weixin user takeover guard failed",
        )
    else:
        require(
            row["native_marker"] == "verified"
            and row["fixture_title"]
            and row["unchanged"]
            and row["skipped"]
            and row["viewer_banner"]
            and row["total_controls"] > 80,
            "missing Viewer Mode, file check or large-window test",
        )
        for frame, selected in zip(views, [False, True]):
            require(
                frame
                == [
                    dict(
                        name="View",
                        role="page tab",
                        actions=["select"],
                        selected=selected,
                        enabled=True,
                    )
                ],
                "unverified or unscoped Office view",
            )


def verify(data, apps, *, source=False):
    job = data["job"]
    run = job["run_id"]
    url = f"https://github.com/nanzhou02/WinBack/actions/runs/{run}/job/{job['id']}"
    require(
        job["name"] == "skill"
        and job["labels"] == ["windows-2022"]
        and job["status"] == "completed"
        and job["conclusion"] == "success"
        and job["html_url"] == url
        and re.fullmatch("[0-9a-f]{40}", job["head_sha"])
        and re.fullmatch("[0-9a-f]{40}", data["tree"]),
        "wrong Windows job",
    )
    setup = data["setup"]
    require(
        any(
            re.fullmatch(
                r"OS=Microsoft Windows Server 2022 Datacenter session=([1-9]\d*) console=\1 active=True focus=True",
                s,
            )
            for s in setup
        )
        and "LAB-Codex verified npm SHA512 0.172.0-alpha.2" in setup
        and sum(bool(re.fullmatch(r"LAB-Review \d+", s)) for s in setup) == 1,
        "missing live desktop or CLI",
    )
    if WX in apps:
        require("LAB-Weixin version=4.2.2.13" in setup, "incorrect client")
    for package, relevant in (("WeChatWin.exe", WX in apps), ("setup.exe", bool(OFFICE & apps))):
        if relevant:
            require(
                f"LAB-package {package} sha256={PACKAGES[package]} signature=Valid" in setup,
                "missing package integrity check",
            )
    if OFFICE & apps:
        require(
            "LAB-Office ViewerMode=1 AutoActivate=0" in setup and "LAB-Office setup=0" in setup,
            "viewer setup missing",
        )
    if source:
        require(
            f"LAB-source {source_digest()}" in setup
            and f"LAB-AgentSource {windows_source()}" in setup,
            "Windows runtime, test harness or Skill has changed",
        )
    rows = data["results"]
    require(
        len(rows) == len(apps) and {r["app"] for r in rows} == apps, "missing or duplicate cases"
    )
    require(
        not any(
            m in json.dumps(rows) for m in ("555-0199", "WB private", "Internal note", "ticket")
        ),
        "restricted content in archive",
    )
    seen = set()
    last = datetime.fromisoformat(job["started_at"])
    end = datetime.fromisoformat(job["completed_at"])
    for row in rows:
        checks(row)
        projections(row)
        for d in row["decisions"]:
            seq = len(seen) + 1
            at = datetime.fromisoformat(d["time"])
            require(
                d["seq"] == seq
                and re.fullmatch(f"WB-{run}-{seq}-[0-9a-f]{{20}}", d["prompt"])
                and last <= at <= end
                and re.fullmatch("[0-9a-f]{40}", d["response"])
                and d["response"] not in seen,
                "unbound, repeated or late response",
            )
            last = at
            seen.add(d["response"])
    return rows


SUITES = {
    "forms": {"chrome", "demo"},
    "apps": {WX, *OFFICE},
}


def check_git(record):
    """Optional local cross-check against the original response commits."""

    def read(commit, fmt):
        require(re.fullmatch("[0-9a-f]{40}", commit), "invalid commit")
        return subprocess.check_output(
            [
                "git",
                "--no-replace-objects",
                "show",
                "-s",
                "--no-show-signature",
                "--format=" + fmt,
                commit,
                "--",
            ],
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1"},
            cwd=ROOT,
            text=True,
            encoding="utf-8",
            timeout=10,
        ).rstrip("\n")

    parent = record["job"]["head_sha"]
    tree = read(parent, "%T")
    require(tree == record["tree"], "wrong fixture tree")
    for row in record["results"]:
        for decision in row["decisions"]:
            response = decision["response"]
            epoch = int(
                datetime.fromisoformat(decision["time"]).astimezone(timezone.utc).timestamp()
            )
            expected = f"{parent} {tree} {epoch} {decision['prompt']} {decision['choice']}"
            require(
                read(response, "%P %T %ct %B") == expected,
                "wrong Git decision, parent, time or tree",
            )
            parent = response


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--source",
        action="store_true",
        help="also compare the live runtime and Skill with this checkout",
    )
    ap.add_argument(
        "--git",
        action="store_true",
        help="check responses against local Git history, requires the lab branch",
    )
    ap.add_argument("--evidence", type=Path, default=ARCHIVE)
    args = ap.parse_args()
    totals = Counter()
    for suite, apps in SUITES.items():
        data = json.loads((args.evidence / (suite + ".json")).read_text(encoding="utf-8"))
        rows = verify(data, apps, source=args.source)
        if args.git:
            check_git(data)
        for row in rows:
            f = row["foreground"]
            counts = Counter(
                {
                    k: f[k]
                    for k in (
                        "received",
                        "switches",
                        "click_up",
                        "samples",
                        "task_keys",
                        "task_clicks",
                        "task_switches",
                    )
                }
            )
            events = [e for e in row["events"] if e["tool"] == "execute"]
            counts.update(
                calls=len(row["events"]), decisions=len(row["decisions"]), executed=len(events)
            )
            for event in events:
                for i, key in enumerate(("keys", "samples", "switches", "clicks")):
                    counts["execute_" + key] += event["after"][i] - event["before"][i]
            totals.update(counts)
            print(row["app"], row["version"], json.dumps(counts))
    print("verified", json.dumps(totals, sort_keys=True))


if __name__ == "__main__":
    main()
