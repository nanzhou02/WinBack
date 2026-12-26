"""Read-only capability probes and preconditions shared with actual job dispatch."""

import hashlib
import io
import os
import subprocess
import time
from collections import Counter
from pathlib import Path

from PIL import Image

from . import access
from .desktop import Stop, require

# A fixture specifies the requested operation, never the route used to perform it.
_INTENTS = {
    "mousepad": ("set_text", None),
    "mate-calc": ("invoke", "result"),
    "thunar": ("invoke", "ORDERS"),
    "inkscape": ("drag", None),
}


def launch(desk, out, app, *, needs_input=False):
    """Build only disposable, newly-created examples. Do not open user documents."""
    require(app in _INTENTS, "unsupported probe application")
    if app == "mousepad":
        path = out / "document.txt"
        path.touch(exist_ok=False)
        args, title = ["mousepad", "--disable-server", str(path)], path.name
    elif app == "mate-calc":
        args, title = ["mate-calc"], "Calculator"
    elif app == "thunar":
        path = out / "Project"
        path.mkdir()
        (path / "ORDERS").mkdir()
        args, title = ["thunar", "-w", str(path)], "Project"
    elif app == "inkscape":
        path = out / "drawing.svg"
        with path.open("x", encoding="utf-8") as f:
            f.write(
                '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="500" viewBox="0 0 800 500"></svg>'
            )
        args, title = ["inkscape", "--with-gui", str(path)], path.name
    else:
        raise Stop("missing application fixture")
    window = desk.launch(args, title, timeout=25, needs_input=needs_input)
    if app == "inkscape":
        time.sleep(0.45)
    return window


def probe(desk, out: Path, app: str, label: str | None = None):
    from .adapter import Target

    window = launch(desk, out, app)
    intent, default = _INTENTS[app]
    if label is not None:
        intent, default = "invoke", label
    return dict(app=app, **inspect_target(Target(window), default, out=out, intent=intent))


def button_state(target, name):
    """Missing, not ambiguous or disabled, is the only ordinary fallback case."""
    try:
        return "available" if access.button_available(target.app, name) else "missing"
    except access.NoBridge:
        return "no_bridge"


def input_evidence(window):
    """Recheck the binding of the authenticated private server and its target."""
    desk = window.desk
    require(
        os.environ.get("WB_VIRTUAL") == "1"
        and desk.name == os.environ.get("DISPLAY")
        and desk.d.has_extension("XTEST"),
        "not a private XTEST display",
    )
    window.guard()
    return dict(private_display=desk.name, focused_window=window.w.id, xtest=True)


def valid_frame(image):
    extrema = image.getextrema()
    return (
        image.mode == "RGB"
        and image.width > 1
        and image.height > 1
        and any(high - low > 8 for low, high in extrema)
    )


def canvas_ready(image):
    return valid_frame(image) and image.width >= 960 and image.height >= 700


def inside(box, size):
    """The complete OCR rectangle must belong to this client, not just its center."""
    if not box or len(box) != 4 or any(type(i) is not int for i in box):
        return False
    x, y, w, h = box
    return w > 0 and h > 0 and 0 <= x < x + w <= size[0] and 0 <= y < y + h <= size[1]


def word_match(words, label):
    hits = [w for w in words if w["word"] == label] if label is not None else []
    result = dict(match="not_requested", hits=len(hits), confidence=None, box=None)
    if label is None:
        return result
    if len(hits) != 1:
        result["match"] = "ambiguous" if hits else "missing"
        return result
    hit = hits[0]
    ok = 75 <= hit["confidence"] <= 100
    result.update(
        match="unique" if ok else "low_confidence", confidence=hit["confidence"], box=hit.get("box")
    )
    return result


def _inspect_controls(target, label):
    info = dict(
        status="missing",
        visited=0,
        visible=0,
        roles={},
        actions={},
        multiline_editors=0,
        buttons=[],
        button="missing" if label is not None else "not_requested",
    )
    try:
        rows, count, complete = access.inventory(target.app)
        buttons = [
            dict(name=r["name"], enabled=r["enabled"], actions=r["actions"])
            for r in rows
            if r["role"] in ("button", "push button")
        ]
        info.update(
            status="available" if complete else "partial",
            visited=count,
            visible=len(rows),
            roles=dict(Counter(r["role"] for r in rows)),
            actions=dict(Counter(a for r in rows for a in r["actions"])),
            multiline_editors=sum(r["editable"] for r in rows),
            buttons=buttons,
        )
        if label is not None:
            try:
                info["button"] = button_state(target, label) if complete else "blocked"
            except Stop as exc:
                info.update(button="blocked", reason=str(exc))
    except access.NoBridge:
        pass
    except (Stop, access.GLib.Error):
        info.update(status="blocked", button="blocked", reason="could not verify accessible tree")
    return info


def _recommend(intent, tree, frame, ocr, active):
    # A probe is never proof that an action succeeded or permission to send it.
    if tree["status"] == "blocked":
        return "STOP", "The target or its accessibility tree could not be verified."
    if intent == "drag":
        # This fixed gesture uses a blank test document, never a partial tree.
        if active and frame["canvas_ready"] and frame["stable"]:
            return "XTEST", "Canvas layout and private focus meet the fixed drag preconditions."
        return "STOP", "Canvas or private focus check failed."
    if tree["status"] == "partial":
        return "STOP", "A partial or unverifiable tree cannot prove a unique control."
    if intent == "invoke":
        if tree["button"] == "available":
            return "AT-SPI", "One exact enabled button exposes one action."
        if tree["button"] == "blocked":
            return "STOP", "An unsafe button cannot be retried using pixels."
        if (
            active
            and frame["verified"]
            and frame["stable"]
            and ocr["match"] == "unique"
            and inside(ocr["box"], (frame["width"], frame["height"]))
        ):
            return (
                "OCR + XTEST",
                "Unique high-confidence word on a stable private window. Explicit click permission required.",
            )
        return "STOP", "No safe exact button or verified visual target."
    if intent == "set_text":
        if tree["multiline_editors"] == 1:
            return "AT-SPI", "One writable multiline field. Recheck Save after a real edit."
        return "STOP", "No unique writable multiline field."
    if tree["visible"]:
        return (
            "AT-SPI",
            "Read control metadata only. Probe an exact label before planning an action.",
        )
    return "STOP", "No verified controls. An explicit target is required."


def inspect_target(target, label=None, *, out=None, intent=None):
    """Observe a caller-approved target. No focus request, input or application edits."""
    from .adapter import recognize

    if intent is None:
        intent = "invoke" if label is not None else "inspect"
    require(label is None or (isinstance(label, str) and label.strip()), "empty target label")
    window = target.window
    window.guard(False)
    tree = _inspect_controls(target, label)
    image = window.image(foreground=False)
    frame = dict(
        verified=valid_frame(image),
        width=image.width,
        height=image.height,
        file=None,
        sha256=None,
        canvas_ready=intent == "drag" and canvas_ready(image),
    )
    if frame["verified"] and out is not None:
        png = io.BytesIO()
        image.save(png, "PNG")
        path = out / "probe.png"
        with path.open("xb") as handle:
            handle.write(png.getvalue())
        with Image.open(path) as check:
            require(
                check.size == image.size and check.tobytes() == image.tobytes(),
                "saved screenshot does not match the captured window",
            )
        frame.update(file=path.name, sha256=hashlib.sha256(png.getvalue()).hexdigest())
    ocr = dict(available=False, words=0, match="unavailable", hits=0, confidence=None, box=None)
    if frame["verified"]:
        try:
            words = recognize(image)
            ocr = dict(available=True, words=len(words), **word_match(words, label))
        except (subprocess.SubprocessError, OSError, ValueError):
            ocr["reason"] = "English OCR unavailable"
    current = window.image(foreground=False)
    frame["stable"] = current.size == image.size and current.tobytes() == image.tobytes()
    active = bool(window.is_active())
    route, reason = _recommend(intent, tree, frame, ocr, active)
    window.guard(False)
    return dict(
        pid=window.proc.pid,
        window=window.w.id,
        display=window.desk.name,
        title=window.title(),
        read_only=True,
        steps=[],
        intent=intent,
        label=label,
        atspi=tree,
        screenshot=frame,
        ocr=ocr,
        private_focus=active,
        recommendation=dict(
            route=route,
            reason=reason,
            verified_action=False,
            private_only=True,
            allow_shared_input=False,
        ),
    )
