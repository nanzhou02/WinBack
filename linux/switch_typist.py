"""Test-only interactive foreground on the sentinel's disposable display.

Alternate real editors, copy the first line from one, switch, type a numbered
line and paste the Chinese marker into the other. No real display or clipboard.
"""

import copy
import csv
import os
import time

from winback.desktop import Window, require, wait_for, xid
from Xlib import X, display
from Xlib.protocol.event import ClientMessage

MARKERS = ("甲方记录 7319", "乙方记录 4826")
FILES = ("foreground.txt", "peer.txt")


def setup(desk, out):
    desk.assert_private()
    require(os.environ.get("WB_VIRTUAL") == "1", "private testing display only")
    for name, marker in zip(FILES, MARKERS):
        with (out / name).open("xb") as f:
            f.write((marker + "\n").encode())
    second = desk.launch(["l3afpad", str(out / FILES[1])], FILES[1])
    first = desk.launch(["mousepad", "--disable-server", str(out / FILES[0])], FILES[0])
    first.move(175, 110)
    return first, second


def type_stream(front, out, started, stop, moving, *, deadline_seconds):
    require(not moving, "switching is a separate foreground scenario")
    desk = copy.copy(front[0].desk)
    desk.d = display.Display(desk.name)
    desk.root = desk.d.screen().root
    try:
        desk.assert_private()
        windows = [
            Window(desk, w.proc, desk.d.create_resource_object("window", w.w.id)) for w in front
        ]
        return _type(windows, out, started, stop, deadline_seconds)
    finally:
        desk.d.close()


def _type(windows, out, started, stop, deadline):
    d = windows[0].desk
    d.assert_private()
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk

    require(Gdk.Display.get_default().get_name() == d.name, "clipboard display mismatch")
    private_clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    client_mask = ~d.d.display.info.resource_id_mask
    atom = d.d.intern_atom("_NET_ACTIVE_WINDOW")
    clipboard = d.d.intern_atom("CLIPBOARD")
    d.root.change_attributes(event_mask=X.PropertyChangeMask)
    focus, owners, samples = [None, None], [None, None], []
    pointer = d.pointer()
    expected = [m + "\n" for m in MARKERS]
    start = time.monotonic()
    turns = 0
    current_owner = None
    focus_waits = []

    def owner():
        return xid(d.d.get_selection_owner(clipboard))

    def check_clipboard(index, marker):
        # L3afpad can re-own CLIPBOARD on paste, even without a background
        # task. Bind it to the editor's own X client, never to a third party.
        value = owner()
        require(
            value
            and value & client_mask == windows[index].w.id & client_mask
            and owners[index] in (None, value)
            and private_clipboard.wait_for_text() == marker
            and owner() == value,
            "wrong clipboard source or Chinese text",
        )
        owners[index] = value
        return value

    def guard(index, clip=None, switching=False):
        windows[index].guard()
        require(d.pointer() == pointer, "unexpected pointer move")
        raw = d.focus()
        # Xfwm may first focus the *intended* GTK top-level window.
        # Its input child gets focus just afterwards. Never send a key
        # while waiting, accept a different child, or wait out a takeover.
        if switching and raw == windows[index].w.id and raw != focus[index]:
            requested = time.monotonic()
            while raw == windows[index].w.id:
                require(time.monotonic() - requested < 0.5, "input child did not acquire focus")
                time.sleep(0.005)
                windows[index].guard()
                require(d.pointer() == pointer, "unexpected motion while switching")
                require(clip is None or owner() == clip, "clipboard changed while switching")
                raw = d.focus()
            focus_waits.append((time.monotonic() - requested) * 1000)
        if focus[index] is None:
            focus[index] = raw
            d.d.create_resource_object("window", raw).change_attributes(
                event_mask=X.FocusChangeMask | X.PointerMotionMask
            )
        require(
            focus[index] == raw,
            f"unexpected input focus on turn {turns}, switching={switching}, expected {focus[index]}, got {raw}, editor {windows[index].w.id}",
        )
        d.d.sync()
        while d.d.pending_events():
            event = d.d.next_event()
            require(
                event.type != X.MotionNotify or (event.root_x, event.root_y) == pointer,
                "unexpected motion event",
            )
            if not switching:
                require(
                    event.type != X.FocusOut
                    and not (event.type == X.PropertyNotify and event.atom == atom),
                    "focus changed outside a scheduled switch",
                )
        if clip is not None:
            actual = owner()
            require(
                actual == clip, f"unexpected clipboard owner {clip} -> {actual} on turn {turns}"
            )

    def chord(index, *keys):
        windows[index].chord(*keys)
        time.sleep(0.065)

    guard(0, switching=True)
    with (
        (out / "input.csv").open("x", newline="") as stream,
        (out / "switches.csv").open("x", newline="") as changes,
    ):
        log, switched = csv.writer(stream), csv.writer(changes)
        log.writerow(("sent_ns", "character", "focus", "mouse_x", "mouse_y", "turn"))
        switched.writerow(
            ("turn", "from", "to", "owner", "after_paste", "sent_ns", "active_ns", "saved_ns")
        )
        # End only after writing and checking a complete pair of lines.
        while not stop.is_set() or turns < 2 or turns % 2:
            require(time.monotonic() - start < deadline, "foreground deadline exceeded")
            src, dst = turns % 2, 1 - turns % 2
            turns += 1
            old, target = windows[src], windows[dst]
            guard(src, current_owner)
            chord(src, "Control_L", "Home")
            chord(src, "Shift_L", "End")
            chord(src, "Control_L", "c")
            clip = check_clipboard(src, MARKERS[src])
            chord(src, "Control_L", "End")
            guard(src, clip)
            target.guard(False)
            change = ClientMessage(
                window=target.w.id,
                client_type=atom,
                data=(32, [2, X.CurrentTime, old.w.id, 0, 0]),
            )
            sent = time.monotonic_ns()
            d.root.send_event(
                change, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask
            )
            d.d.sync()
            wait_for(target.is_active, "planned foreground switch", timeout=3)
            guard(dst, clip, switching=True)
            active = time.monotonic_ns()
            chord(dst, "Control_L", "End")
            prefix = f"editor {'ab'[dst]} {turns:04d} "
            for segment in (prefix, " ok\n"):
                for char in segment:
                    guard(dst, clip)
                    instant = time.monotonic_ns()
                    target.type_ascii(char, pause=0)
                    log.writerow(
                        (instant, "Return" if char == "\n" else char, focus[dst], *pointer, turns)
                    )
                    samples.append(instant)
                    if len(samples) == 3:
                        started.set()
                    time.sleep(0.038)
                if segment == prefix:
                    guard(dst, clip)
                    chord(dst, "Control_L", "v")
                    clip = check_clipboard(1 if dst == 1 and owner() != clip else src, MARKERS[src])
                    current_owner = clip
            guard(dst, clip)
            expected[dst] += prefix + MARKERS[src] + " ok\n"
            path = out / FILES[dst]
            chord(dst, "Control_L", "s")
            wait_for(
                lambda: path.exists() and path.read_bytes() == expected[dst].encode(),
                "exact typed and pasted UTF-8 document",
                timeout=3,
            )
            guard(dst, clip)
            switched.writerow(
                (turns, src, dst, owners[src], clip, sent, active, time.monotonic_ns())
            )
            stream.flush()
            changes.flush()

    for file, content in zip(FILES, expected):
        require((out / file).read_bytes() == content.encode(), "unexpected final document")
    windows[0].image(out / "foreground.png")
    guard(0, current_owner)
    return dict(
        pid=windows[0].proc.pid,
        other_pid=windows[1].proc.pid,
        windows=[w.w.id for w in windows],
        display=d.name,
        focus=focus,
        clipboard_owners=owners,
        resource_id_mask=d.d.display.info.resource_id_mask,
        pointer_start=pointer,
        pointer_end=d.pointer(),
        planned_moves=0,
        planned_switches=turns,
        planned_input_waits=len(focus_waits),
        longest_input_wait_ms=round(max(focus_waits, default=0.0), 2),
        verified_pastes=turns,
        clipboard_paste_exact=True,
        samples=len(samples),
        exact=True,
        unplanned_focus_changes=0,
        unexpected_pointer_motion=0,
        elapsed_seconds=round(time.monotonic() - start, 3),
        max_send_interval_ms=round(max(b - a for a, b in zip(samples, samples[1:])) / 1e6, 2),
    )
