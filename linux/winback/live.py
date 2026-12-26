"""Plan one foreground-free interaction against the live UI, without app profiles."""

import base64
import hashlib
import io
import json
import secrets
import subprocess
import time

from . import capabilities, controls
from .access import NoBridge
from .adapter import recognize, unique_word
from .desktop import Stop, require

PAGE = 80


def validate(job):
    """Validate the exact intent before querying the GUI."""
    op = job.get("op")
    if op in ("point", "drag"):
        keys = {"op", "frame", "start"} | ({"finish"} if op == "drag" else set())
        require(set(job) == keys, "point or drag requires the latest private visual frame")
        for key in keys - {"op", "frame"}:
            p = job[key]
            require(
                isinstance(p, list) and len(p) == 2 and all(type(v) is int for v in p),
                "invalid frame coordinates",
            )
        return
    require(op in ("click", "set", "toggle", "select"), "unsupported live action")
    key = "ref" if "ref" in job else "target"
    keys = {"op", key} | ({"text"} if op == "set" else set())
    require(
        set(job) == keys and isinstance(job[key], str) and job[key].strip(),
        "provide either ref or exact target; only set takes text",
    )
    if op == "set":
        text = job["text"]
        require(
            isinstance(text, str)
            and len(text) <= 20000
            and "\x00" not in text
            and "\r" not in text,
            "invalid text",
        )
        text.encode("utf-8")


def digest(frame):
    return (frame.size, hashlib.sha256(frame.tobytes()).hexdigest())


def snapshot_key(entry, key):
    packed = json.dumps(entry, sort_keys=True).encode()
    return hashlib.blake2s(packed, key=key, digest_size=16).hexdigest()


def details(row):
    result = {
        k: v
        for k, v in row.items()
        if k
        in (
            "name",
            "role",
            "actions",
            "enabled",
            "visible",
            "multiline",
            "focused",
            "rect",
            "checked",
            "selected",
        )
    }
    result["name"] = row["name"][:160]
    if not row["enabled"]:
        result["actions"] = []
    return result


def bounds_candidate(row):
    # No emulation of another widget action or guessing among multiple actions.
    return (
        row["enabled"]
        and row["visible"]
        and row.get("raw_actions") == 0
        and row.get("role") in ("page tab", "button", "push button", "link", "list item")
        and "select" not in row["actions"]
        and row.get("rect")
    )


def semantic_action(row, op):
    """Map activation to the widget's own operation without inventing a keystroke."""
    if op == "click":
        if (
            row["role"] in ("radio button", "radio menu item", "page tab")
            and "select" in row["actions"]
        ):
            return "select"
        if "toggle" in row["actions"]:
            return "toggle"
    return op


def matching(rows, job, key):
    if "ref" in job:
        hits = [row for row in rows if row["visible"] and snapshot_key(row, key) == job["ref"]]
        require(len(hits) == 1, "stale control reference; observe again")
    else:
        hits = [row for row in rows if row["name"] == job["target"]]
        require(len(hits) <= 1, "ambiguous label; observe and use a single ref")
    if hits:
        row = hits[0]
        require(row["visible"] and row["enabled"], "hidden or disabled control")
        return row


def same_word_area(a, b):
    """Only collapse near-identical positions across different OCR layouts."""
    x, y, w, h = a
    u, v, s, t = b
    overlap = max(0, min(x + w, u + s) - max(x, u)) * max(0, min(y + h, v + t) - max(y, v))
    return overlap > 0.65 * max(w * h, s * t)


def words(image):
    try:
        sparse = recognize(image)
        dense = recognize(image, mode=6)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise Stop("local OCR unavailable") from exc
    # The sparse mode can miss an entire column next to a paragraph. Preserve
    # a low score or a duplicate in either pass instead of trying clicks.
    merged = list(sparse)
    seen = set()
    for item in dense:
        matches = [
            i
            for i, old in enumerate(sparse)
            if i not in seen
            and old["word"] == item["word"]
            and same_word_area(old["box"], item["box"])
        ]
        if len(matches) == 1:
            idx = matches[0]
            merged[idx] = min((sparse[idx], item), key=lambda hit: hit["confidence"])
            seen.add(idx)
        else:
            merged.append(item)
    return merged


class Live:
    """This instance never changes the original process, window or X display."""

    def __init__(self, window, out):
        self.window = window
        self.pending = None
        self.seen_bridge = False
        self._invalidate()

    def _invalidate(self):
        self.key = secrets.token_bytes(32)
        self.preview = None

    def _scan(self):
        win = self.window
        win.guard()
        try:
            app, rows, complete = controls.inspect(win)
            self.seen_bridge = True
            require(complete, "incomplete control tree; visual fallback prohibited")
        except NoBridge:
            require(not self.seen_bridge, "accessibility bridge disappeared; stop")
            app, rows = None, []
        win.guard()
        return app, rows

    def _frame(self):
        image = self.window.image()
        require(capabilities.valid_frame(image), "empty window image")
        return image

    def _observe(self, request, visual):
        app, rows = self._scan()
        start = request.get("offset", 0)
        visible = [row for row in rows if row["visible"]]
        page = []
        for row in visible[start : start + PAGE]:
            item = details(row)
            item["ref"] = snapshot_key(row, self.key)
            if (row["enabled"] and semantic_action(row, "click") != "click") or (
                visual and bounds_candidate(row)
            ):
                item["actions"] = [*item["actions"], "click"]
            page.append(item)
        report = dict(
            window=self.window.w.id,
            title=self.window.title()[:240],
            atspi=app is not None,
            visual_allowed=visual,
            controls=page,
            visible=len(visible),
            next_offset=start + PAGE if start + PAGE < len(visible) else None,
        )
        if request.get("visual"):
            require(visual, "visual access not authorized")
            image = self._frame()
            buf = io.BytesIO()
            image.save(buf, "PNG")
            require(buf.tell() <= 3200000, "preview too large")
            report.update(
                _png=base64.b64encode(buf.getvalue()).decode("ascii"), size=list(image.size)
            )
            try:
                report["ocr"] = words(image)[:200]
            except Stop:
                report["ocr"] = None
            self.preview = None
            report["stable"] = digest(image) == digest(self._frame())
            if app is None and report["stable"]:
                token = secrets.token_hex(16)
                self.preview = token, digest(image)
                report["frame"] = token
        return report

    def _resolve(self, job, visual):
        """Select once from current evidence. Never catch an action failure to try pixels."""
        app, rows = self._scan()
        win, op = self.window, job["op"]
        proof = dict(op=op, window=win.w.id, title=win.title(), atspi=app is not None)
        row = None
        if op not in ("point", "drag"):
            row = matching(rows, job, self.key)
            if row is not None:
                proof["control"] = snapshot_key(row, self.key)
                op = semantic_action(row, op)
                if op in row["actions"]:
                    require(op != "select" or not row.get("selected"), "control already selected")
                    require(
                        op != "set" or row.get("multiline") or "\n" not in job["text"],
                        "line break in single-line field",
                    )
                    return app, row, dict(**proof, route="AT-SPI", action=op)
                require(op == "click" and bounds_candidate(row), "unsupported control operation")
            else:
                require(op == "click" and "target" in job, "no matching control")
        require(visual, "no authorized background method for this target")
        image = self._frame()
        proof["image"] = digest(image)
        if op in ("point", "drag"):
            require(
                app is None and self.preview == (job["frame"], proof["image"]),
                "need an unchanged visual-only preview",
            )
            point = job["start"]
            if op == "drag":
                win.point(*job["finish"])
            proof.update(route="XTEST", point=point)
        else:
            if row is not None:
                box = row["rect"]
                proof.update(route="AT-SPI bounds + XTEST")
            else:
                label = job["target"]
                require(len(label.split()) == 1, "OCR requires one exact word")
                hit = unique_word(words(image), label)
                box = hit["box"]
                proof.update(route="OCR + XTEST", confidence=hit["confidence"])
            require(capabilities.inside(box, image.size), "invalid target bounds")
            x, y, w, h = box
            proof.update(box=box, point=[x + w // 2, y + h // 2])
            if row is None:
                # A fragment of a disabled/unsupported control's label must not
                # turn into an OCR workaround for the semantic checks above.
                px, py = proof["point"]
                for entry in rows:
                    if not entry["visible"] or not entry.get("rect"):
                        continue
                    x, y, w, h = entry["rect"]
                    if x <= px < x + w and y <= py < y + h:
                        require(
                            entry["enabled"]
                            and not entry["raw_actions"]
                            and not ({"select", "toggle", "set"} & set(entry["actions"])),
                            "OCR overlaps a registered control; use its exact reference",
                        )
        win.point(*proof["point"])
        require(proof["image"] == digest(self._frame()), "unstable window image")
        return app, row, proof

    def _prepare(self, job, visual):
        self.pending = None
        validate(job)
        _, row, proof = self._resolve(job, visual)
        nonce = secrets.token_hex(16)
        self.pending = nonce, time.monotonic() + 60, job, proof
        summary = dict(
            _nonce=nonce,
            route=proof["route"],
            op=job["op"],
            action=proof.get("action", job["op"]),
            window=proof["window"],
            private_pointer=proof["route"] != "AT-SPI",
            submitted=False,
        )
        if row:
            summary["control"] = details(row)
        for field in ("target", "ref", "start", "finish"):
            if field in job:
                summary[field] = job[field]
        if "text" in job:
            summary["characters"] = len(job["text"])
        for field in ("box", "confidence"):
            if field in proof:
                summary[field] = proof[field]
        return summary

    def _execute(self, nonce, visual):
        pending, self.pending = self.pending, None
        require(pending and pending[0] == nonce, "unknown or spent intent")
        _, expires, job, planned = pending
        require(time.monotonic() < expires, "intent expired")
        app, row, current = self._resolve(job, visual)
        require(current == planned and time.monotonic() < expires, "live target or method changed")
        self._invalidate()
        win = self.window
        win.guard()
        if current["route"] == "AT-SPI":
            outcome = controls.perform(win, app, row, current["action"], job.get("text"))
        else:
            evidence = capabilities.input_evidence(win)
            require(digest(self._frame()) == current["image"], "visual target moved")
            if job["op"] == "drag":
                win.drag(*current["point"], *job["finish"])
            else:
                win.click(*current["point"])
            outcome = dict(submitted=True, verified=False, evidence=evidence)
        return dict(
            outcome,
            op=job["op"],
            action=current.get("action", job["op"]),
            route=current["route"],
            window=win.w.id,
            time_ns=time.monotonic_ns(),
        )

    def handle(self, request):
        command = request["command"]
        visual = request.get("visual_allowed") is True
        if command == "observe":
            return self._observe(request, visual)
        if command == "read":
            app, rows = self._scan()
            row = matching(rows, request, self.key)
            require(row is not None, "no matching control")
            return controls.perform(self.window, app, row, "read")
        if command == "plan":
            return self._prepare(request["job"], visual)
        if command == "execute":
            return self._execute(request["nonce"], visual)
        raise Stop("unknown live command")
