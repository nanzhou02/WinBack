"""Capability-based dispatch. Never retry a side effect through another backend."""

import csv
import io
import subprocess
import time

from . import access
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
            confidence=round(float(r["conf"]), 1),
            box=[int(r[k]) for k in ("left", "top", "width", "height")],
        )
        for r in rows
        if r["level"] == "5" and r["text"]
    ]


def unique_word(words, name):
    hits = [r for r in words if r["word"] == name]
    require(
        len(hits) == 1 and hits[0]["confidence"] >= 75, "OCR ambiguous, missing or low confidence"
    )
    return hits[0]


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
            self._app = access.root(self.window.proc.pid)
        return self._app

    def record(self, route, action, **details):
        self.steps.append(dict(route=route, action=action, time_ns=time.monotonic_ns(), **details))

    def text(self, value):
        access.set_text(self.app, value)
        self.record("AT-SPI", "set_text", characters=len(value))

    def isolated(self):
        require(self.allow_input, "input disabled on this target")
        self.window.guard()
        return self.window

    def invoke(self, name, *, visual_clicks=None):
        # Probe first. A disabled or ambiguous control stops the action.
        try:
            available = access.button_available(self.app, name)
        except access.NoBridge:
            # No action has yet been attempted. All other errors remain fatal.
            available = False
        if available:
            access.press(self.app, name)
            self.record("AT-SPI", "press", label=name)
            return
        require(visual_clicks in (1, 2), "no button and no authorized visual fallback")
        win = self.isolated()
        first = win.image()
        hit = unique_word(recognize(first), name)
        x, y, w, h = hit["box"]
        current = win.image()
        require(
            first.size == current.size and first.tobytes() == current.tobytes(),
            "frame changed during OCR",
        )
        win.click(x + w // 2, y + h // 2, visual_clicks)
        self.record("OCR + XTEST", "click", clicks=visual_clicks, **hit)

    def draw(self, start, end):
        win = self.isolated()
        win.drag(*start, *end)
        self.record("XTEST", "drag", start=start, end=end)

    def key(self, *keys):
        self.isolated().chord(*keys)
        self.record("XTEST", "shortcut", keys=list(keys))

    def describe(self):
        return dict(
            pid=self.window.proc.pid,
            window=self.window.w.id,
            display=self.window.desk.name,
            steps=self.steps,
        )
