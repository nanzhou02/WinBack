"""Independent release checks shared by the Windows job and offline replay."""

import hashlib
from pathlib import Path

CORE = {"chrome", "chrome-app", "notepad", "demo"}
OFFICE = {"word", "excel", "powerpoint"}
WEIXIN = {"wechat"}
CLASSIC = {"wechat-classic"}
WEIXIN_CLICK = {"wechat-click"}
WEIXIN_PROVIDER = "Weixin.WM_LBUTTONDOWN+WM_LBUTTONUP"
COUNTERS = (
    "target_samples",
    "foreground_mismatches",
    "foreign_events",
    "lost_focus",
    "pointer_changes",
    "clipboard_changes",
    "unknown",
    "input_errors",
)


def source_digest():
    """Bind evidence to the adapter and harness, independent of checkout EOL."""
    root = Path(__file__).resolve().parents[2]
    patterns = (
        "windows/*.cs",
        "windows/Start.cmd",
        "bridge/*.py",
        "tests/windows_lab/*.*",
        ".github/workflows/windows-desktop-lab.yml",
    )
    files = {
        p.relative_to(root).as_posix() for glob in patterns for p in root.glob(glob) if p.is_file()
    }
    digest = hashlib.sha256()
    for name in sorted(files):
        content = (root / name).read_bytes().replace(b"\r\n", b"\n")
        digest.update(name.encode("utf-8") + b"\0" + hashlib.sha256(content).digest())
    return digest.hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check_foreground(f, switching):
    require(f["clean"] is True and f["exact"] is True, "foreground mismatch")
    require(f["switching"] is switching, "wrong foreground mode")
    for counter in COUNTERS:
        require(f[counter] == 0, f"unexpected {counter}")
    for task, total in (
        ("task_keys", "key_events"),
        ("task_samples", "samples"),
        ("task_ms", "elapsed_ms"),
    ):
        require(0 < f[task] < f[total], f"no measured overlap for {task}")
    require(0 < f["max_gap_ms"] <= f["task_ms"], "no usable polling interval")
    require(0 < f["max_key_gap_ms"] <= f["task_ms"], "no usable input interval")
    require(
        f["sent"] == f["received"] == f["key_events"] + len("WB-paste") * f["marker_pastes"],
        "lost or extra characters",
    )
    require(f["switches"] == f["marker_pastes"], "missed clipboard exercise")
    if switching:
        require(0 < f["task_switches"] <= f["switches"], "no switches during broker activity")
    else:
        require(f["switches"] == f["task_switches"] == 0, "unexpected editor switch")


def check(row, switching):
    app = row["app"]
    require(app in CORE | OFFICE | WEIXIN | CLASSIC | WEIXIN_CLICK, "unknown case")
    require(
        not row.get("issue") and row["controls"] > 0 and not row["dialog"],
        "unexpected window",
    )
    check_foreground(row["foreground"], switching)
    if app in WEIXIN | CLASSIC:
        settings = "Settings" if app in CLASSIC else "Network proxy settings"
        if app in CLASSIC:
            require(row["write_blocked"] is True, "unsafe classic client plan")
        require(
            row["outcome"] == "verified-read-only"
            and not row["can_act"]
            and not row["submissions"]
            and row["labels"] == ["Transfer files only", settings, "Close"]
            and row["checks_passed"] == 3,
            "Weixin read-only task failed",
        )
        return
    require(row["outcome"] == "verified" and row["can_act"], "effect not verified")
    if app in WEIXIN_CLICK:
        f = row["foreground"]
        guards = ("hold", "hold_spent", "hold_unchanged", "take", "take_spent",
                  "native_take", "take_unchanged")
        require(all(row["user_control"][k] is True for k in guards), "lost a user-control guard")
        require(
            f["wrong_clicks"] == 0
            and 0 < f["task_clicks"] < f["click_attempts"] == f["click_down"] == f["click_up"],
            "missing or misdirected foreground mouse click",
        )
        require(
            row["actions"] == {"click": 1}
            and row["route"] == "weixin-button"
            and row["providers"] == [WEIXIN_PROVIDER] * 6
            and row["submissions"] == ["click"] * 6
            and row["pages"] == ["proxy", "login"] * 3
            and row["denied"] in (["Transfer files only", "Close", "Save", "Use proxy"], ["仅传输文件", "关闭", "保存", "使用代理"])
            and row["replay_blocked"] is True
            and row["goal_verified"] is True,
            "incomplete or unsafe Weixin page transitions",
        )
        return
    if app in CORE:
        require(row["readback"] is True, "text changed")
        wanted = ["set"]
        if app != "notepad":
            require(row["response"] is True, "missing response to click")
            wanted += ["click"]
        if app.startswith("chrome"):
            require(row["form_controls"] is True, "checkbox or radio failed")
            wanted += ["toggle", "select"]
    elif app in OFFICE:
        require(
            row["fixture_title"]
            and row["viewer_banner"]
            and row["document_marker"]
            and (
                row["native_marker"] == "verified"
                or app == "powerpoint"
                and row.get("ocr_marker") is True
            ),
            "wrong Office fixture",
        )
        require(row["view_selected"], "no Office tab change")
        require(row["file_unchanged"] is True, "Office file changed during a viewer operation")
        wanted = ["select"]
    route = "win32-edit" if app == "notepad" else "uia"
    api = {
        "set": "EM_REPLACESEL" if app == "notepad" else "LegacyIAccessible.SetValue",
        "click": "LegacyIAccessible.DoDefaultAction",
        "toggle": "LegacyIAccessible.DoDefaultAction",
        "select": "LegacyIAccessible.Select",
    }
    require(row["submissions"] == wanted, "missing, additional or reordered action")
    require(
        row["route"] == route and row["providers"] == [api[a] for a in wanted], "wrong provider"
    )


if __name__ == "__main__":
    print("LAB-source", source_digest())
