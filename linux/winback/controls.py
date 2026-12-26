"""Inspect one bound AT-SPI window and perform at most one semantic action.

The caller re-inspects before dispatch. Only focused_input sends opt-in
private keys. No operation moves focus or accesses the clipboard.
"""

import os
import time
from collections import deque

from . import access
from .access import Atspi, GLib, NoBridge
from .desktop import Stop, require

__all__ = ["inspect", "perform", "NoBridge"]

_LIMIT = 4096
_TEXT_LIMIT = 65536
_STATE = Atspi.StateType
_ROLE = Atspi.Role
_RADIO = {_ROLE.RADIO_BUTTON, _ROLE.RADIO_MENU_ITEM}
_TOGGLE = {_ROLE.CHECK_BOX, _ROLE.CHECK_MENU_ITEM, _ROLE.TOGGLE_BUTTON}
if hasattr(_ROLE, "SWITCH"):
    _TOGGLE.add(_ROLE.SWITCH)


class InspectionInterrupted(Stop):
    """An AT-SPI provider failed while traversing the tree, before any action."""


def _protect(node):
    """Reject a password anywhere in the frame, before exporting metadata."""
    require(node.get_role() != _ROLE.PASSWORD_TEXT, "protected window")
    attrs = node.get_attributes() or {}
    for key, value in attrs.items():
        key, value = key.lower(), value.lower()
        if key in {"password", "protected", "is-password"}:
            require(value in {"0", "no", "false"}, "protected window")
        if key in {"type", "text-input-type", "input-type", "html-input-type", "input-purpose"}:
            require(value not in {"password", "pin"}, "protected window")


def _bounds(window):
    geo = window.w.get_geometry()
    return (*window.origin(), geo.width, geo.height)


def _action(node, row):
    """Only one unambiguous semantic action. Never call a focus operation."""
    count = row["raw_actions"]
    if count not in (1, 2):
        return None
    # Some providers expose a conventional SetFocus next to Press or Toggle.
    actions = [(i, node.get_action_name(i) or "") for i in range(count)]
    semantic = [(i, name) for i, name in actions if name.casefold() != "setfocus"]
    if len(semantic) != 1:
        return None
    index, name = semantic[0]
    row["action_name"] = name
    row["action_index"] = index
    return name.casefold()


def _entry(node, parent, bounds):
    _protect(node)
    states = node.get_state_set()
    role = node.get_role()
    raw = node.get_n_actions() if node.get_action_iface() is not None else 0
    require(raw >= 0, "unavailable AT-SPI action count")
    actions = []
    row = dict(
        path=node.path,
        role=node.get_role_name(),
        name=node.get_name() or "",
        enabled=states.contains(_STATE.ENABLED) and states.contains(_STATE.SENSITIVE),
        visible=access._shown(states),
        actions=actions,
        raw_actions=raw,
    )
    action = _action(node, row)
    click = action in {"click", "press", "activate"}

    editable = states.contains(_STATE.EDITABLE)
    if node.get_text_iface() is not None:
        actions.append("read")
        if (
            editable
            and not states.contains(_STATE.READ_ONLY)
            and node.get_editable_text_iface() is not None
        ):
            actions.append("set")
            row["multiline"] = states.contains(_STATE.MULTI_LINE)
            row["focused"] = states.contains(_STATE.FOCUSED)

    if role in _RADIO:
        row["selected"] = states.contains(_STATE.CHECKED)
        if click or action == "toggle":
            actions.append("select")
    elif role in _TOGGLE or states.contains(_STATE.CHECKABLE):
        row["checked"] = (
            None if states.contains(_STATE.INDETERMINATE) else states.contains(_STATE.CHECKED)
        )
        if (click or action == "toggle") and row["checked"] is not None:
            actions.append("toggle")
    else:
        if states.contains(_STATE.SELECTABLE):
            row["selected"] = states.contains(_STATE.SELECTED)
            if parent is not None and parent.get_selection_iface() is not None:
                actions.append("select")
                row["selection_parent"] = parent.path
            elif action in {"select", "toggle"}:
                actions.append("select")
        # Activate on an editable entry can submit an entire form.
        if click and not editable:
            actions.append("click")

    if row["visible"] and node.get_component_iface() is not None:
        rect = node.get_extents(Atspi.CoordType.SCREEN)
        ox, oy, width, height = bounds
        x, y = rect.x - ox, rect.y - oy
        if 0 <= x < x + rect.width <= width and 0 <= y < y + rect.height <= height:
            row["rect"] = [x, y, rect.width, rect.height]
    return row


def inspect(window):
    """Return app, JSON-safe entries and completeness. A partial scan grants nothing."""
    window.guard(False)
    try:
        app = access.root(window.proc.pid, timeout=1.5)
        app._winback_controls = None
        if getattr(window, "scoped", False) is True:
            frame = access.bind_active(app, window)
        else:
            access.bind_window(app, window.title())
            frame = access._single_frame(app)
        bounds = _bounds(window)
        # Limit the tree to this frame. Include hidden and disabled descendants
        # so that missing permission cannot be mistaken for missing support.
        pending = deque([(frame, None, None)])
        rows, targets = [], {}
        complete = True
        while pending:
            node, parent, index = pending.popleft()
            if node is None or node.app != app.app or not node.path or node.path in targets:
                complete = False
                continue
            if node.get_state_set().contains(_STATE.DEFUNCT):
                complete = False
                continue
            row = _entry(node, parent, bounds)
            rows.append(row)
            targets[node.path] = (node, parent, index)
            count = node.get_child_count()
            budget = _LIMIT - len(rows) - len(pending)
            if not 0 <= count <= budget:
                complete = False
            pending.extend((node.get_child_at_index(i), node, i) for i in range(min(count, budget)))
        access._pump()
        access._guard(app)
        window.guard(False)
        if complete:
            app._winback_controls = (window, targets)
        return app, rows, complete
    except GLib.Error as exc:
        raise InspectionInterrupted("AT-SPI inspection failed") from exc


def _read(node):
    count = Atspi.Text.get_character_count(node)
    require(0 <= count <= _TEXT_LIMIT, "text outside readable size limit")
    value = Atspi.Text.get_text(node, 0, count)
    # Providers count either Unicode scalar values or UTF-16 code units.
    require(
        isinstance(value, str)
        and (len(value) == count or len(value.encode("utf-16-le")) == count * 2),
        "incomplete AT-SPI text",
    )
    return value


def focused_input(window, app, entry, text, *, submit):
    """Opt-in private keys only into a positively identified, empty, focused field."""
    require(
        entry["visible"]
        and entry["enabled"]
        and "set" in entry["actions"]
        and entry.get("focused")
        and not entry.get("multiline"),
        "private typing requires an active single-line field",
    )
    node = app._winback_controls[1][entry["path"]][0]

    def check_value(value):
        access._pump()
        window.input_guard()
        access._guard(app, node)
        _protect(node)
        require(
            node.get_state_set().contains(_STATE.FOCUSED) and _read(node) == value,
            "field focus or text changed; do not replay",
        )

    try:
        check_value("")
        if submit:
            for i, ch in enumerate(text):
                check_value(text[:i])
                window.type_ascii(ch, pause=0.035)
            check_value(text)
    except GLib.Error as exc:
        raise Stop("private text entry interrupted; do not replay") from exc


def _verify(window, app, node, entry, op, text):
    # Wait only for read-back. Never repeat the operation, including on timeout.
    deadline = time.monotonic() + 0.75
    while True:
        access._pump()
        window.guard(False)
        access._guard(app, node)
        _protect(node)
        require(
            node.path == entry["path"] and node.get_role_name() == entry["role"], "control changed"
        )
        states = node.get_state_set()
        if op == "set":
            if _read(node) == text:
                return
        elif op == "toggle":
            if (
                not states.contains(_STATE.INDETERMINATE)
                and states.contains(_STATE.CHECKED) != entry["checked"]
            ):
                return
        elif states.contains(_STATE.CHECKED if node.get_role() in _RADIO else _STATE.SELECTED):
            return
        require(time.monotonic() < deadline, "AT-SPI action could not be verified; do not retry")
        time.sleep(0.05)


def perform(window, app, entry, op, text=None):
    """Revalidate the freshly inspected reference. A click acknowledges dispatch only."""
    require(isinstance(entry, dict) and isinstance(entry.get("path"), str), "invalid control")
    require(op in ("read", "set", "click", "select", "toggle"), "unknown operation")
    if op == "set":
        require(
            isinstance(text, str) and len(text) <= _TEXT_LIMIT and "\0" not in text, "invalid text"
        )
        try:
            require(len(text.encode("utf-16-le")) <= 2 * _TEXT_LIMIT, "text too long to verify")
        except UnicodeEncodeError as exc:
            raise Stop("malformed Unicode") from exc
    else:
        require(text is None, "unexpected text")
    if op != "read":
        require(
            not window.desk.read_only and os.environ.get("WB_PROBE_ONLY") != "1", "read-only probe"
        )
    cache = getattr(app, "_winback_controls", None)
    require(cache and cache[0] is window, "complete fresh inspection required")
    target = cache[1].get(entry.get("path"))
    require(target, "unknown control in this window")
    node, parent, index = target
    app._winback_controls = None
    try:
        window.guard(False)
        access._pump()
        access._guard(app, node)
        if parent is not None:
            require(parent.get_child_at_index(index) == node, "control moved")
        current = _entry(node, parent, _bounds(window))
        require(current == entry, "control changed")
        require(
            op in current["actions"] and current["visible"] and current["enabled"],
            "unavailable action",
        )
        if op == "read":
            value = _read(node)
            access._guard(app, node)
            _protect(node)
            return dict(submitted=False, verified=True, text=value)
        if op == "select" and current["selected"]:
            return dict(submitted=False, verified=True)
        if op == "set" and not current["multiline"]:
            require("\n" not in text and "\r" not in text, "line break in single-line field")
        by_parent = op == "select" and "selection_parent" in current
        if by_parent:
            access._guard(app, parent)
            require(parent.get_child_at_index(index) == node, "selection changed")
        window.guard(False)
        if by_parent:
            accepted = parent.select_child(index)
        elif op == "set":
            accepted = node.set_text_contents(text)
        else:
            accepted = node.do_action(current["action_index"])
        require(accepted, "AT-SPI rejected action; do not retry")
        if op != "click":
            _verify(window, app, node, current, op, text)
        return dict(submitted=True, verified=op != "click")
    except GLib.Error as exc:
        raise Stop("AT-SPI operation failed; do not retry") from exc
