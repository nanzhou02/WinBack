"""Recheck recorded Windows desktop runs without accessing a live desktop."""

import argparse
import json
import re
from pathlib import Path

from windows_lab.checks import (
    CLASSIC,
    CORE,
    OFFICE,
    WEIXIN,
    WEIXIN_CLICK,
    check,
    require,
    source_digest,
)

EVIDENCE = Path(__file__).resolve().parent / "evidence" / "windows"
BASELINE_SOURCE = "13e12d8166dd6d5c596aa57acae1639faa849cdcf551a0610ea1e1700be8471d"
# Pins for this recorded experiment. Leave old evidence independently
# verifiable if the live job changes to a newer installer.
PACKAGES = {
    "WeChatWin.exe": "B844DE4F3A13C3BCA14B5946FAC657C91CC4A2BFAA7F61FA227CFD9E28BB58E3",
    "WeChatClassic.exe": "C29FC05630CFC95EF6483F6B5B52AABFE74265BB260E210E78AE437D305D8990",
    "setup.exe": "DAEA2A1C2BEEF16E88DDED58916B9C4D816FF247E76EE5EBB41C3810FEE16BE1",
}
STATS = (
    "samples",
    "task_samples",
    "key_events",
    "task_keys",
    "sent",
    "received",
    "switches",
    "task_switches",
    "marker_pastes",
    "task_ms",
)


def check_metadata(record, apps):
    job, setup, rows = record["job"], record["setup"], record["results"]
    require(
        job["status"] == "completed" and job["conclusion"] == "success" and record["issues"] == [],
        "incomplete Windows job",
    )
    expected_url = (
        f"https://github.com/nanzhou02/WinBack/actions/runs/{job['run_id']}/job/{job['id']}"
    )
    require(
        job["html_url"] == expected_url and re.fullmatch("[0-9a-f]{40}", job["head_sha"]),
        "bad metadata",
    )
    require(
        any(
            re.fullmatch(
                r"OS=Microsoft Windows Server 2022 Datacenter session=([1-9]\d*) console=\1 active=True focus=True",
                s,
            )
            for s in setup
        ),
        "no active console baseline",
    )
    hashes = [s.split()[-1] for s in setup if s.startswith("LAB-source ")]
    require(len(hashes) == 1 and re.fullmatch("[0-9a-f]{64}", hashes[0]), "unknown source")
    require(len(rows) == len(apps) and {r["app"] for r in rows} == apps, "wrong or duplicate cases")
    for app in apps:
        require(
            sum(
                bool(re.fullmatch(rf"LAB-setup {app} VERSION \d+(\.\d+){{3}}( .*)?", s))
                for s in setup
            )
            == 1,
            f"{app} missing or ambiguous version",
        )
    if OFFICE & apps:
        require(
            "LAB-Office ViewerMode=1 AutoActivate=0" in setup and "LAB-Office setup=0" in setup,
            "no Viewer Mode setup evidence",
        )
    if CLASSIC & apps:
        require(
            "LAB-setup wechat-classic WINDOW requested-write=True" in setup,
            "classic denial was not tested against a writable grant",
        )
    if WEIXIN_CLICK & apps:
        require(
            "LAB-Weixin version=4.2.2.13" in setup
            and "LAB-setup wechat-click VERSION 4.2.2.13" in setup
            and "LAB-setup wechat-click WINDOW Qt51514QWindowIcon root=True enabled=True fixture=False"
            in setup
            and not any(s.startswith("LAB-Office") for s in setup),
            "unexpected Weixin version, root or application suite",
        )
    for filename, group in (
        ("WeChatWin.exe", WEIXIN | WEIXIN_CLICK),
        ("WeChatClassic.exe", CLASSIC),
        ("setup.exe", OFFICE),
    ):
        if group & apps:
            require(
                f"LAB-package {filename} sha256={PACKAGES[filename]} signature=Valid" in setup,
                "no package validation evidence",
            )
    return hashes[0], rows


def verify_job(record, apps, switching):
    digest, rows = check_metadata(record, apps)
    for row in rows:
        check(row, switching)
        app = row["app"]
        if app in OFFICE:
            require(row["native_marker"] == "verified", "no independent Office readback")
        if app == "word":
            require(row["uia_marker"] is True, "no Word UIA text")
        if app == "powerpoint":
            require(row["ocr_marker"] is True and row["ocr_count"] > 0, "no PowerPoint OCR")
    return digest, rows


def check_takeover(record):
    """The test client intentionally returns the window to the user after planning."""
    _, rows = check_metadata(record, CORE)
    for r in rows:
        require(
            r["outcome"] == "verified-takeover"
            and not r.get("issue")
            and not r["submissions"]
            and r["user_in_target"] is True
            and r["execution_blocked"] is True
            and r["replay_blocked"] is True
            and r["native_blocked"] is True
            and r["original_unchanged"] is True,
            "target takeover did not stop writes",
        )
        provider = "EM_REPLACESEL" if r["app"] == "notepad" else "LegacyIAccessible.SetValue"
        require(r["provider"] == provider, "wrong takeover test provider")
        f = r["foreground"]
        require(
            f["clean"] is False
            and f["lost_focus"] == f["foreign_events"] == 1
            and 0 < f["target_samples"] == f["foreground_mismatches"] < f["samples"]
            and f["exact"] is True
            and 0 < f["sent"] == f["received"] == f["key_events"]
            and all(
                f[k] == 0
                for k in ("unknown", "input_errors", "pointer_changes", "clipboard_changes")
            ),
            "monitor missed a deliberate foreground change or recorded an unrelated change",
        )
    return len(rows)


def summarize(hashes, runs, count, stats=STATS):
    require(len(hashes) == 1, "different tested source trees")
    return {
        "source": hashes.pop(),
        "jobs": count,
        "cases": len(runs),
        "submissions": sum(len(row["submissions"]) for row in runs),
        **{k: sum(row["foreground"][k] for row in runs) for k in stats},
        "max_gap_ms": max(row["foreground"]["max_gap_ms"] for row in runs),
        "max_key_gap_ms": max(row["foreground"]["max_key_gap_ms"] for row in runs),
    }


def verify(directory=EVIDENCE, compare_source=False):
    seen, run_ids = set(), set()

    def load(name):
        record = json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))
        job = record["job"]
        require(job["id"] not in seen and job["run_id"] not in run_ids, "repeated job or run")
        seen.add(job["id"])
        run_ids.add(job["run_id"])
        return record

    def pair(groups, stats=STATS):
        hashes, runs = set(), []
        for prefix, apps in groups:
            for suffix, switching in (("fixed", False), ("switching", True)):
                sha, rows = verify_job(load(f"{prefix}-{suffix}"), apps, switching)
                hashes.add(sha)
                runs.extend(rows)
        return summarize(hashes, runs, 2 * len(groups), stats)

    # Preserve the original six jobs and their exact source digest. They
    # cannot establish what a later adapter does in an Office viewer.
    baseline = pair((("core", CORE), ("apps", OFFICE | WEIXIN), ("classic", CLASSIC)))
    require(baseline["source"] == BASELINE_SOURCE, "unexpected historical source")
    baseline["separate_takeover_checks"] = check_takeover(load("takeover"))
    navigation = pair(
        (("weixin42", WEIXIN_CLICK),),
        STATS + ("click_attempts", "click_down", "click_up", "task_clicks"),
    )
    sha, rows = verify_job(load("weixin42-regression"), CORE, True)
    require(sha == navigation["source"], "different source for the core regression")
    regression = summarize({sha}, rows, 1)
    if compare_source:
        require(
            navigation["source"] == source_digest(),
            "the current adapter or lab differs from the recorded source",
        )
    return {"baseline": baseline, "weixin42": navigation, "core_regression": regression}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", action="store_true", help="also compare local adapter and lab sources"
    )
    print(json.dumps(verify(compare_source=parser.parse_args().source), indent=2))
