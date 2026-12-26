"""Offline checks for the two-editor foreground exercise, using synthetic data."""

import csv
from itertools import groupby

from verify_live import check, load

FRONT = ("report.json", "input.csv", "foreground.png", "foreground.txt", "peer.txt", "switches.csv")


def read(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def verify_front(front, client):
    report = load(front / "report.json")
    stats = report["foreground"]
    check(
        report["ok"] is True
        and report["command_exit"] == 0
        and report["switching"] is True
        and not report["moving"]
        and client["client_display"] == stats["display"] == report["display"]
        and stats["pid"] != stats["other_pid"]
        and stats["other_pid"]
        not in {v[k] for v in client["apps"].values() for k in ("pid", "server_pid")}
        | {report["server_pid"]},
        "switching test did not run in independent processes",
    )
    check(
        stats["exact"]
        and stats["clipboard_paste_exact"]
        and stats["unplanned_focus_changes"]
        == stats["unexpected_pointer_motion"]
        == stats["planned_moves"]
        == 0
        and len(set(stats["focus"])) == len(set(stats["windows"])) == 2
        and stats["pointer_start"] == stats["pointer_end"],
        "unexpected foreground state",
    )
    events = read(front / "input.csv")
    changes = read(front / "switches.csv")
    grouped = [(i, list(rows)) for i, rows in groupby(events, key=lambda row: int(row["turn"]))]
    check(
        len(changes) == stats["planned_switches"] == stats["verified_pastes"] == len(grouped)
        and len(changes) >= 2
        and len(changes) % 2 == 0,
        "unpaired switches",
    )
    markers = ("甲方记录 7319", "乙方记录 4826")
    expected = [m + "\n" for m in markers]
    owners = {}
    mask = stats["resource_id_mask"]
    check(
        mask > 0
        and len(set(stats["clipboard_owners"])) == 2
        and len({w & ~mask for w in stats["windows"]}) == 2
        and all(
            stats["windows"][k] & ~mask
            == stats["clipboard_owners"][k] & ~mask
            == stats["focus"][k] & ~mask
            for k in range(2)
        ),
        "clipboard or focus belongs to a different X client",
    )
    last = overlapping = 0
    for i, (change, (turn, rows)) in enumerate(zip(changes, grouped), 1):
        src, dst = (i - 1) % 2, i % 2
        owner = int(change["owner"])
        check(
            i == int(change["turn"]) == turn
            and src == int(change["from"])
            and dst == int(change["to"])
            and owner > 0
            and owner == stats["clipboard_owners"][src]
            and (
                int(change["after_paste"]) == owner
                or (dst == 1 and int(change["after_paste"]) == stats["clipboard_owners"][dst])
            )
            and owners.setdefault(src, owner) == owner,
            "switch order or clipboard owner mismatch",
        )
        sent, active, saved = [int(change[k]) for k in ("sent_ns", "active_ns", "saved_ns")]
        check(
            last < sent < active < int(rows[0]["sent_ns"]) <= int(rows[-1]["sent_ns"]) < saved,
            "invalid switch time",
        )
        last = saved
        overlapping += report["start_ns"] < sent < saved < report["end_ns"]
        check(
            all(
                int(row["focus"]) == stats["focus"][dst]
                and [int(row[k]) for k in ("mouse_x", "mouse_y")] == stats["pointer_start"]
                for row in rows
            ),
            "wrong foreground or pointer during input",
        )
        entered = "".join("\n" if r["character"] == "Return" else r["character"] for r in rows)
        prefix = f"editor {'ab'[dst]} {i:04d} "
        check(entered == prefix + " ok\n", "wrong keystroke sequence")
        expected[dst] += prefix + markers[src] + " ok\n"
    check(len(set(owners.values())) == 2 and overlapping >= 2, "missing concurrent handoffs")
    for name, text in zip(("foreground.txt", "peer.txt"), expected):
        check((front / name).read_bytes() == text.encode(), "editor text or Chinese paste mismatch")
    times = [int(r["sent_ns"]) for r in events]
    gaps = [(b - a) / 1e6 for a, b in zip(times, times[1:])]
    count = sum(report["start_ns"] < t < report["end_ns"] for t in times)
    check(
        len(times) == stats["samples"]
        and 0 < count == report["concurrent_keys"]
        and min(gaps) > 0
        and round(max(gaps), 2) == stats["max_send_interval_ms"],
        "invalid concurrent input timeline",
    )
    report["concurrent_switches"] = overlapping
    return report, times, gaps
