"""PID-scoped AT-SPI controls. No focus, keyboard, pointer or clipboard calls."""

import os
import time
from collections import deque
from pathlib import Path

import gi

from .desktop import Stop, require

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib  # noqa: E402


class NoBridge(Stop):
    """The live target did not register on this private accessibility bus."""


def _identity(pid):
    """Retain the process start tick, not just a reusable Linux PID."""
    directory = Path("/proc") / str(pid)
    try:
        require(directory.stat().st_uid == os.getuid(), "target not owned by this user")
        fields = (directory / "stat").read_bytes().rsplit(b") ", 1)[1].split()
        require(fields[0] not in (b"Z", b"X"), "target has exited")
        return pid, int(fields[19])
    except (OSError, IndexError, ValueError) as exc:
        raise Stop("cannot verify target process") from exc


def _pump():
    # GTK rebuilds menus and changes enabled states asynchronously.
    ctx = GLib.MainContext.default()
    for _ in range(256):
        if not ctx.pending():
            break
        ctx.iteration(False)


def root(pid: int, timeout=5):
    """Find the specified process's single registered application on this bus."""
    require(type(pid) is int and pid > 0, "invalid target PID")
    expected = _identity(pid)
    deadline = time.monotonic() + timeout
    Atspi.init()
    while True:
        _pump()
        require(_identity(pid) == expected, "target process changed")
        desktop = Atspi.get_desktop(0)
        matches = []
        unreadable = False
        if desktop is not None:
            for index in range(desktop.get_child_count()):
                try:
                    candidate = desktop.get_child_at_index(index)
                    if candidate is not None and candidate.get_process_id() == pid:
                        matches.append(candidate)
                except GLib.Error:
                    unreadable = True
                    continue  # An application can exit during registration.
        require(len(matches) <= 1, "multiple accessible roots for target PID")
        if matches:
            app = matches[0]
            if app.get_role() == Atspi.Role.APPLICATION and app.get_child_count() > 0:
                app._winback_identity = expected
                # A cached AT-SPI root can outlive a dialog. The next scan binds
                # a new window after this process-level check.
                _guard(app, verify_frame=False)
                return app
        if time.monotonic() >= deadline:
            if desktop is not None and not matches and not unreadable:
                raise NoBridge("target has no accessible root")
            raise Stop("no AT-SPI application for target PID; check accessibility bridge")
        time.sleep(0.05)


def _guard(app, node=None, *, verify_frame=True):
    expected = getattr(app, "_winback_identity", None)
    require(
        expected and _identity(expected[0]) == expected and app.get_process_id() == expected[0],
        "target process no longer matches",
    )
    if verify_frame and hasattr(app, "_winback_frame"):
        bound = getattr(app, "_winback_active_window", None)
        frame = (
            _active_frame(app, bound)
            if bound is not None and bound is not False
            else _single_frame(app)
        )
        require(frame.path == app._winback_frame, "accessible window changed")
    if node is not None:
        require(
            node.app == app.app and node.get_process_id() == expected[0],
            "control outside target application",
        )
        if hasattr(node, "clear_cache_single"):
            node.clear_cache_single()
        require(
            node.get_role() != Atspi.Role.PASSWORD_TEXT and _available(node.get_state_set()),
            "protected, disabled or unavailable control",
        )


def _frames(app):
    count = app.get_child_count()
    require(0 < count <= 32, "unexpected top-level window count")
    frames = []
    for i in range(count):
        node = app.get_child_at_index(i)
        require(node is not None and node.app == app.app, "unverified application child")
        if _shown(node.get_state_set()):
            frames.append(node)
    return frames


def _single_frame(app):
    frames = _frames(app)
    require(len(frames) == 1, "no unique visible accessible window")
    return frames[0]


def _active_frame(app, window):
    """Resolve an active X client to one visible accessibility top-level."""
    window.guard()
    frames = _frames(app)
    active = [f for f in frames if f.get_state_set().contains(Atspi.StateType.ACTIVE)]
    if len(frames) == 1 and not active:
        active = frames
    require(len(active) == 1, "ambiguous active accessible window")
    frame = active[0]
    title = window.title()
    # GTK gives some untitled, owned message boxes a role name ("Information")
    # only on the accessibility bus. Still require a matching active modal,
    # a verified transient parent and geometry before admitting such a box.
    alert = (
        not title
        and getattr(window, "owned_modal", False) is True
        and frame.get_role() == Atspi.Role.ALERT
        and frame.get_state_set().contains(Atspi.StateType.MODAL)
    )
    require(
        (frame.get_name() or "") == title or alert, "active window and accessibility title mismatch"
    )
    # AT-SPI bounds may include WM borders. Require the active frame to cover
    # the client center if there is another visible frame or the title is empty.
    if len(frames) > 1 or not title:
        rect = frame.get_extents(Atspi.CoordType.SCREEN)
        x, y = window.origin()
        geo = window.w.get_geometry()
        cx, cy = x + geo.width // 2, y + geo.height // 2
        require(
            rect.x <= cx < rect.x + rect.width and rect.y <= cy < rect.y + rect.height,
            "active accessible window and X client bounds disagree",
        )
    return frame


def bind_active(app, window):
    _pump()
    _guard(app, verify_frame=False)
    frame = _active_frame(app, window)
    app._winback_active_window = window
    app._winback_frame = frame.path
    return frame


def bind_window(app, title):
    """Require one matching top-level window. Retain its path as the title changes."""
    _pump()
    _guard(app, verify_frame=False)
    app._winback_active_window = None
    frame = _single_frame(app)
    require(title and frame.get_name() == title, "window and accessibility title mismatch")
    app._winback_frame = frame.path
    return app


def _shown(states):
    return (
        states.contains(Atspi.StateType.SHOWING)
        and states.contains(Atspi.StateType.VISIBLE)
        and not states.contains(Atspi.StateType.DEFUNCT)
    )


def _available(states):
    return (
        _shown(states)
        and states.contains(Atspi.StateType.ENABLED)
        and states.contains(Atspi.StateType.SENSITIVE)
    )


def _scan(root, limit):
    """Bound both IPC and queue size. Partial results are for diagnostics only."""
    require(type(limit) is int and limit > 0, "invalid AT-SPI control limit")
    _pump()
    _guard(root)
    result, seen, pending = [], set(), deque([root])
    complete = True
    while pending:
        node = pending.popleft()
        if node is None or node.app != root.app:
            complete = False
            continue
        if node.path in seen:
            continue
        seen.add(node.path)
        if node.get_role() == Atspi.Role.PASSWORD_TEXT or node.get_state_set().contains(
            Atspi.StateType.DEFUNCT
        ):
            continue
        result.append(node)
        count = node.get_child_count()
        budget = limit - len(seen) - len(pending)
        if count < 0 or count > budget:
            complete = False
        pending.extend(node.get_child_at_index(i) for i in range(min(count, budget)))
    _guard(root)
    return result, complete


def nodes(root, limit=400):
    """Traverse only this app's live controls. Never act on a truncated search."""
    items, complete = _scan(root, limit)
    require(complete, "AT-SPI tree incomplete or larger than the control limit")
    return items


def _editable(node, states):
    return (
        _available(states)
        and states.contains(Atspi.StateType.EDITABLE)
        and states.contains(Atspi.StateType.MULTI_LINE)
        and not states.contains(Atspi.StateType.READ_ONLY)
        and node.get_text_iface() is not None
        and node.get_editable_text_iface() is not None
    )


def _actions(node):
    if node.get_action_iface() is None:
        return []
    return [node.get_localized_name(i) or "" for i in range(node.get_n_actions())]


def _visible(controls):
    """Expose visible control metadata only. Never read text bodies here."""
    result = []
    for node in controls:
        states = node.get_state_set()
        if not _shown(states):
            continue
        result.append(
            {
                "role": node.get_role_name(),
                "name": ""
                if states.contains(Atspi.StateType.EDITABLE)
                else (node.get_name() or "")[:160],
                "enabled": _available(states),
                "editable": _editable(node, states),
                "actions": _actions(node),
            }
        )
    return result


def inventory(root, limit=400):
    """Visible metadata, number of nodes visited and completeness of the scan."""
    controls, complete = _scan(root, limit)
    return _visible(controls), len(controls), complete


def snapshot(root):
    return _visible(nodes(root))


def _field(app):
    fields = [n for n in nodes(app) if _editable(n, n.get_state_set())]
    require(len(fields) == 1, "expected exactly one writable multiline field")
    field = fields[0]
    _guard(app, field)
    require(_editable(field, field.get_state_set()), "text control changed")
    return field


def field_evidence(app):
    field = _field(app)
    return dict(role=field.get_role_name(), multiline_editors=1, writable=True)


def read_text(root):
    field = _field(root)
    return Atspi.Text.get_text(field, 0, -1)


def set_text(root, text):
    """Replace the unique multiline value through EditableText, without focusing."""
    require(os.environ.get("WB_PROBE_ONLY") != "1", "read-only probe cannot modify text")
    require(isinstance(text, str) and "\x00" not in text, "invalid text value")
    field = _field(root)
    require(field.set_text_contents(text), "AT-SPI rejected text replacement")
    _guard(root, field)
    require(Atspi.Text.get_text(field, 0, -1) == text, "text did not match after replacement")
    return True


def _button(root, name, controls):
    """Check disabled and hidden buttons too, before allowing a different route."""
    require(isinstance(name, str) and name.strip(), "empty accessible name")
    role = Atspi.Role.BUTTON if hasattr(Atspi.Role, "BUTTON") else Atspi.Role.PUSH_BUTTON
    matches = [n for n in controls if n.get_role() == role and n.get_name() == name]
    if not matches:
        return None
    require(len(matches) == 1, "multiple buttons with that exact name")
    button = matches[0]
    _guard(root, button)
    require(
        button.get_role() == role
        and button.get_name() == name
        and button.get_action_iface() is not None
        and button.get_n_actions() == 1,
        "button changed or lacks a unique action",
    )
    return button


def button_available(root, name):
    """Return False for a missing button only. Never route around a failed guard."""
    try:
        return _button(root, name, nodes(root)) is not None
    except GLib.Error as exc:
        raise Stop("unable to verify the target button") from exc


def press(root, name, *, button_only=False):
    """Invoke one exact, visible and enabled accessible action. Never retry a click."""
    require(os.environ.get("WB_PROBE_ONLY") != "1", "read-only probe cannot invoke actions")
    controls = nodes(root)
    target = _button(root, name, controls)
    if target is None:
        require(not button_only, "button disappeared before action")
        matches = [
            n
            for n in controls
            if _available(n.get_state_set())
            and n.get_action_iface() is not None
            and n.get_name() == name
            and n.get_n_actions()
        ]
        require(len(matches) == 1, "expected exactly one enabled control with that exact name")
        target = matches[0]
    _guard(root, target)
    require(
        target.get_name() == name and target.get_n_actions() == 1, "ambiguous or changed action"
    )
    require(target.do_action(0), "AT-SPI action rejected")
    return True
