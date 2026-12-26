"""A test-only typist. Always confined to a separate authenticated reference X server."""

import copy
import csv
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from Xlib import X, display

from . import access, jobs
from .adapter import unique_word
from .desktop import Stop, Window, require, wait_for


def place(window, **params):
    window.w.configure(**params)
    window.desk.d.sync()
    time.sleep(0.23)


def bounds(window):
    geo = window.w.get_geometry()
    return (*window.origin(), geo.width, geo.height)


def blocked(action):
    try:
        action()
    except Stop as exc:
        return str(exc)
    raise Stop("negative test did not stop")


MARKER = b"clipboard check 7319\n"


def type_stream(front, out, started, stop, moving, *, deadline_seconds=100):
    # Use a dedicated client connection. No Xlib connection is shared between threads.
    d = copy.copy(front.desk)
    d.d = display.Display(d.name)
    d.root = d.d.screen().root
    w = Window(d, front.proc, d.d.create_resource_object("window", front.w.id))
    samples, expected = [], []
    counts = {"focus_out": 0, "unexpected_pointer_motion": 0, "active_changes": 0}
    w.guard()
    focus, initial = d.focus(), d.pointer()
    pointer = initial
    moves = 0
    clipboard = d.d.intern_atom("CLIPBOARD")
    owner = d.d.get_selection_owner(clipboard)
    require(hasattr(owner, "id"), "no clipboard owner")
    watch = d.d.create_resource_object("window", focus)
    watch.change_attributes(event_mask=X.FocusChangeMask | X.PointerMotionMask)
    under_mouse = d.root
    for _ in range(18):
        child = under_mouse.query_pointer().child
        if not hasattr(child, "query_pointer"):
            break
        under_mouse = child
    if under_mouse.id != watch.id and under_mouse.id != d.root.id:
        under_mouse.change_attributes(event_mask=X.PointerMotionMask)
    d.root.change_attributes(event_mask=X.PropertyChangeMask)
    active_atom = d.d.intern_atom("_NET_ACTIVE_WINDOW")
    d.d.sync()

    def check():
        w.guard()
        raw, xy = d.focus(), d.pointer()
        while d.d.pending_events():
            event = d.d.next_event()
            if event.type == X.FocusOut:
                counts["focus_out"] += 1
            if event.type == X.MotionNotify and (
                not moving or (event.root_x, event.root_y) != pointer
            ):
                counts["unexpected_pointer_motion"] += 1
            if event.type == X.PropertyNotify and event.atom == active_atom:
                counts["active_changes"] += 1
        require(d.d.get_selection_owner(clipboard) == owner, "clipboard owner changed")
        require(
            raw == focus and xy == pointer and sum(counts.values()) == 0,
            "interference detected on reference display: " + str(counts),
        )
        return raw, xy

    try:
        start_ns = time.monotonic_ns()
        line = 0
        with (out / "input.csv").open("x", newline="") as f:
            log = csv.writer(f)
            log.writerow(("sent_ns", "character", "focus", "mouse_x", "mouse_y"))
            while not stop.is_set() or not samples:
                require(
                    time.monotonic_ns() - start_ns < deadline_seconds * 10**9,
                    "test exceeded deadline",
                )
                line += 1
                for char in f"user {line:04d} typing normally\n":
                    if moving and len(samples) and len(samples) % 13 == 0:
                        check()
                        px = 205 if moves % 2 == 0 else 310
                        pointer = w.point(px, 260)
                        w.move(px, 260)
                        moves += 1
                    raw, xy = check()
                    ts = time.monotonic_ns()
                    w.type_ascii(char, pause=0)
                    samples.append(ts)
                    log.writerow((ts, "Return" if char == "\n" else char, raw, *xy))
                    expected.append(char)
                    if len(samples) == 3:
                        started.set()
                    time.sleep(0.038)
                f.flush()
            check()
        w.chord("Control_L", "v")
        time.sleep(0.18)
        check()
        w.chord("Control_L", "s")
        original = MARKER + "".join(expected).encode("ascii") + MARKER
        (out / "expected.txt").write_bytes(original)
        written = out / "foreground.txt"
        wait_for(
            lambda: written.exists() and written.stat().st_size > len(MARKER), "foreground save"
        )
        time.sleep(0.25)
        check()
        require(
            written.read_bytes() == original,
            "input differs from expected bytes, see foreground.txt",
        )
        w.image(out / "foreground.png")
        return dict(
            pid=w.proc.pid,
            window=w.w.id,
            display=d.name,
            focus=focus,
            pointer_start=initial,
            pointer_end=pointer,
            planned_moves=moves,
            clipboard_paste_exact=True,
            samples=len(samples),
            exact=True,
            **counts,
            elapsed_seconds=round((samples[-1] - samples[0]) / 1e9, 3),
            max_send_interval_ms=round(max(b - a for a, b in zip(samples, samples[1:])) / 1e6, 2),
        )
    finally:
        d.d.close()


def timed(name, action, background=None):
    if background:
        require(not background.is_active(), "target unexpectedly focused")
    begin = time.monotonic_ns()
    result = action()
    if background:
        require(not background.is_active(), "target unexpectedly focused after action")
    return dict(name=name, start_ns=begin, end_ns=time.monotonic_ns(), **result)


def reference(d, out, signals):
    calc = jobs.calculator(d)
    place(calc.window, x=20, y=60)
    edit = jobs.editor(d, out)
    place(edit.window, x=600, y=120, width=510, height=380)
    path = out / "foreground.txt"
    path.write_bytes(MARKER)
    front = d.launch(["mousepad", "--disable-server", str(path)], path.name)
    place(front, x=540, y=55, width=650, height=570)
    front.move(310, 260)
    time.sleep(0.22)
    front.guard()
    for key in ("a", "c", "End"):
        front.chord("Control_L", key)
        time.sleep(0.12)
    x, y, w, h = bounds(edit.window)
    fx, fy, fw, fh = bounds(front)
    covered = fx <= x and fy <= y and fx + fw >= x + w and fy + fh >= y + h

    def check_layout():
        stack = list(d.prop(d.root, "_NET_CLIENT_LIST_STACKING"))
        require(
            covered
            and bounds(edit.window) == (x, y, w, h)
            and bounds(front) == (fx, fy, fw, fh)
            and stack.index(edit.window.w.id) < stack.index(front.w.id),
            "test document not fully behind foreground editor",
        )

    check_layout()
    safety = dict(
        unfocused_input=blocked(lambda: edit.window.guard(True)),
        input_permission=blocked(lambda: calc.isolated()),
        disabled_save=blocked(lambda: access.button_available(edit.app, "Save")),
        ambiguous_ocr=blocked(lambda: unique_word([dict(word="ABC")] * 2, "ABC")),
        out_of_bounds=blocked(lambda: front.point(50000, 10)),
    )
    # The foreground stream runs independently of both AT-SPI and the graphics worker.
    started, stop = threading.Event(), threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        writer = pool.submit(type_stream, front, out, started, stop, (signals / "moving").exists())
        try:
            if not started.wait(5):
                stop.set()
                writer.result()
                raise Stop("typing never started")
            (signals / "ready").touch()
            results = [
                timed(
                    "Mousepad",
                    lambda: jobs.write(edit, out, "WinBack Linux\n后台写入测试 2026\n"),
                    edit.window,
                ),
                timed("MATE Calculator", lambda: jobs.multiply(calc, out, 37, 19), calc.window),
            ]
            deadline = time.monotonic() + 74
            while not (signals / "finished").exists():
                if writer.done():
                    writer.result()
                require(time.monotonic() < deadline, "graphics worker timeout")
                time.sleep(0.08)
        finally:
            stop.set()
        stats = writer.result()
    check_layout()
    require(results[1]["ocr_confirmed"], "independent calculator OCR failed")
    return dict(
        apps=results,
        foreground=stats,
        guards=safety,
        layout=dict(
            foreground=bounds(front),
            editor=bounds(edit.window),
            calculator=bounds(calc.window),
            editor_fully_covered=covered,
        ),
    )


def graphics(d, out):
    return dict(
        apps=[
            timed("Thunar", lambda: jobs.folder(d, out, "batch-2026")),
            timed("Inkscape", lambda: jobs.rectangle(d, out, (0.60, 0.63))),
        ]
    )
