"""Independent release checks shared by the Windows job and offline replay."""

CORE = {"chrome", "chrome-app", "notepad", "demo"}
OFFICE = {"word", "excel", "powerpoint"}
WEIXIN = {"wechat"}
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
    require(app in CORE | OFFICE | WEIXIN, "unknown case")
    require(row["outcome"] == "verified" and not row.get("issue"), "effect not verified")
    require(row["controls"] > 0 and row["can_act"] and not row["dialog"], "unexpected window")
    check_foreground(row["foreground"], switching)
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
        require(row["fixture_title"] and row["document_marker"], "wrong Office fixture")
        require(row["view_selected"], "no Office tab change")
        wanted = ["select"]
    else:
        require(row["mode_changed"], "Weixin did not change mode")
        wanted = ["click"]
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
