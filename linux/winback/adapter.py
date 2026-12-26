"""Capability-based dispatch. Never retry a side effect through another backend."""

import csv
import io
import subprocess
import time

from . import access, capabilities
from .desktop import require


def recognize(image, mode=11):
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    data = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", str(mode), "tsv"],
        input=buf.getvalue(),
        capture_output=True,
        timeout=12,
        check=True,
    )
    rows = csv.DictReader(io.StringIO(data.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE)
    return [
        dict(
            word=r["text"],
            confidence=float(r["conf"]),
            box=[int(r[k]) for k in ("left", "top", "width", "height")],
        )
        for r in rows
        if r["level"] == "5" and r["text"]
    ]


def unique_word(words, name):
    require(
        capabilities.word_match(words, name)["match"] == "unique",
        "OCR ambiguous, missing or low confidence",
    )
    return next(r for r in words if r["word"] == name)


class Target:
    """The caller must explicitly permit pointer/key operations per new private window."""

    def __init__(self, window, allow_input=False):
        self.window = window
        self.allow_input = allow_input
        self._app = None
        self.steps = []

    @property
    def app(self):
        self.window.guard(False)
        if self._app is None:
            app = access.root(self.window.proc.pid)
            self._app = access.bind_window(app, self.window.title())
        return self._app

    def record(self, route, action, **details):
        self.steps.append(dict(route=route, action=action, time_ns=time.monotonic_ns(), **details))

    def text(self, value):
        evidence = access.field_evidence(self.app)
        access.set_text(self.app, value)
        self.record("AT-SPI", "set_text", characters=len(value), evidence=evidence)

    def isolated(self):
        require(self.allow_input, "input disabled on this target")
        self.window.guard()
        return self.window

    def invoke(self, name, *, visual_clicks=None, expected_route=None):
        # Probe first. A disabled or ambiguous control stops the action.
        state = capabilities.button_state(self, name)
        route = "AT-SPI" if state == "available" else "OCR + XTEST"
        require(expected_route is None or route == expected_route, "method changed since probe")
        if state == "available":
            access.press(self.app, name, button_only=True)
            self.record("AT-SPI", "press", label=name, evidence=dict(button=state, actions=1))
            return
        require(
            state in ("missing", "no_bridge")
            and type(visual_clicks) is int
            and visual_clicks in (1, 2),
            "no button and no authorized visual fallback",
        )
        win = self.isolated()
        first = win.image()
        require(capabilities.valid_frame(first), "blank frame")
        hit = unique_word(recognize(first), name)
        require(capabilities.inside(hit["box"], first.size), "invalid OCR bounds")
        x, y, w, h = hit["box"]
        current = win.image()
        require(
            first.size == current.size and first.tobytes() == current.tobytes(),
            "frame changed during OCR",
        )
        evidence = capabilities.input_evidence(win)
        evidence.update(button=state, match="unique", stable=True, size=list(first.size))
        win.click(x + w // 2, y + h // 2, visual_clicks)
        self.record("OCR + XTEST", "click", clicks=visual_clicks, evidence=evidence, **hit)

    def draw(self, start, end):
        win = self.isolated()
        evidence = capabilities.input_evidence(win)
        frame = win.image()
        require(capabilities.canvas_ready(frame), "canvas no longer available")
        evidence.update(size=list(frame.size), canvas_ready=True)
        win.drag(*start, *end)
        self.record("XTEST", "drag", start=start, end=end, evidence=evidence)

    def key(self, *keys):
        win = self.isolated()
        evidence = capabilities.input_evidence(win)
        win.chord(*keys)
        self.record("XTEST", "shortcut", keys=list(keys), evidence=evidence)

    def describe(self):
        return dict(
            pid=self.window.proc.pid,
            window=self.window.w.id,
            display=self.window.desk.name,
            steps=self.steps,
        )
