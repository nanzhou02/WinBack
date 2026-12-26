"""X11 backend confined to a freshly created, authenticated Xvfb instance."""

import contextlib
import os
import re
import subprocess
import time
from pathlib import Path

from PIL import Image
from Xlib import XK, X, display, error
from Xlib.ext import xtest
from Xlib.protocol.event import ClientMessage


class Stop(RuntimeError):
    """A target or precondition is not safe to use."""


class FocusChanged(Stop):
    """The current X client lost focus while a window transition was in progress."""


def require(condition, message):
    if not condition:
        raise Stop(message)


def wait_for(probe, description, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = probe()
            if value:
                return value
        except (error.BadWindow, error.BadDrawable):
            pass
        time.sleep(0.06)
    raise Stop("timeout: " + description)


def xid(obj):
    return getattr(obj, "id", obj)


class Desktop:
    def __init__(self):
        screen = os.environ.get("DISPLAY", "")
        require(re.fullmatch(r":[1-9][0-9]{2,4}", screen), "refuse default or shared display")
        require(
            os.environ.get("WB_VIRTUAL") == "1" and os.environ.get("DBUS_SESSION_BUS_ADDRESS"),
            "missing isolated worker environment",
        )
        lock = Path("/tmp") / (".X" + screen[1:] + "-lock")
        self.server = int(lock.read_text().strip())
        self.server_proc = Path("/proc") / str(self.server)
        require(self.server_proc.stat().st_uid == os.getuid(), "display owner mismatch")
        argv = (self.server_proc / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
        auth = os.fsencode(os.environ["XAUTHORITY"])
        auth_path = Path(os.environ["XAUTHORITY"]).resolve(strict=True)
        require(
            auth_path.is_relative_to(Path(os.environ["TMPDIR"]).resolve())
            and auth_path.stat().st_uid == os.getuid()
            and auth_path.stat().st_mode & 0o077 == 0,
            "need private display credentials",
        )
        require(
            (self.server_proc / "exe").resolve().name == "Xvfb"
            and os.fsencode(screen) in argv
            and b"-auth" in argv
            and argv[argv.index(b"-auth") + 1] == auth
            and b"-ac" not in argv
            and b"-nolisten" in argv
            and b"tcp" in argv,
            "unverified Xvfb",
        )
        self.name = screen
        self.read_only = os.environ.get("WB_PROBE_ONLY") == "1"
        self.auth = os.environ["XAUTHORITY"]
        self.bus = os.environ["DBUS_SESSION_BUS_ADDRESS"]
        self.lock = lock
        self.server_start = self._start_tick()
        self.assert_private()
        self.d = display.Display(screen)
        require(self.d.has_extension("XTEST"), "XTEST required on private display")
        self.root = self.d.screen().root
        self.log = open(Path(os.environ["HOME"]) / "apps.log", "ab")
        self.children = []
        self.wm = self._start(["xfwm4", "--compositor=off"])

        def wm_ready():
            require(self.wm.poll() is None, "private window manager exited")
            atom = "_NET_SUPPORTING_WM_CHECK"
            window = self.prop(self.root, atom)
            if len(window):
                wm = self.d.create_resource_object("window", int(window[0]))
                return (
                    self.prop(wm, atom) == window
                    and len(self.prop(self.root, "_NET_SUPPORTED")) > 0
                )

        wait_for(wm_ready, "private window manager")
        time.sleep(0.35)

    def _start_tick(self):
        return (self.server_proc / "stat").read_bytes().rsplit(b") ", 1)[1].split()[19]

    def assert_private(self):
        """Fail closed if a display, its owner process or the worker binding changed."""
        require(
            os.environ.get("WB_VIRTUAL") == "1"
            and not os.environ.get("WAYLAND_DISPLAY")
            and os.environ.get("DISPLAY") == self.name
            and os.environ.get("XAUTHORITY") == self.auth
            and os.environ.get("DBUS_SESSION_BUS_ADDRESS") == self.bus
            and self.lock.read_text().strip() == str(self.server)
            and self._start_tick() == self.server_start,
            "lost private display binding; foreground fallback prohibited",
        )

    def _start(self, argv):
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=self.log, stderr=self.log)
        self.children.append(p)
        return p

    def close(self):
        for p in reversed(self.children):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
        self.d.close()
        self.log.close()

    def prop(self, window, name):
        prop = window.get_full_property(self.d.intern_atom(name), X.AnyPropertyType)
        return prop.value if prop else []

    def names(self, window):
        title = self.prop(window, "_NET_WM_NAME")
        return (
            title.decode("utf8", "replace")
            if isinstance(title, bytes)
            else (window.get_wm_name() or "")
        )

    def pid(self, window):
        prop = self.prop(window, "_NET_WM_PID")
        return int(prop[0]) if len(prop) else 0

    def pointer(self):
        point = self.root.query_pointer()
        return (point.root_x, point.root_y)

    def focus(self):
        return xid(self.d.get_input_focus().focus)

    def top(self, window):
        w = window
        for _ in range(18):
            if not hasattr(w, "query_tree") or w.id == self.root.id:
                return 0
            if self.pid(w) and w.id in self.prop(self.root, "_NET_CLIENT_LIST"):
                return w.id
            w = w.query_tree().parent
        return 0

    def active(self):
        raw = self.prop(self.root, "_NET_ACTIVE_WINDOW")
        if len(raw) and int(raw[0]):
            return self.d.create_resource_object("window", int(raw[0]))

    def launch(self, argv, title="", timeout=16, *, needs_input=True):
        p = self._start(argv)

        def find():
            require(p.poll() is None, "application exited early: " + argv[0])
            for wid in self.prop(self.root, "_NET_CLIENT_LIST"):
                w = self.d.create_resource_object("window", int(wid))
                if (
                    self.pid(w) == p.pid
                    and title in self.names(w)
                    and w.get_attributes().map_state == X.IsViewable
                ):
                    return Window(self, p, w)

        result = wait_for(find, "visible target " + argv[0] + " " + title, timeout)
        time.sleep(0.36)
        if needs_input:
            # Some WMs map their first client without assigning input focus. This request
            # runs only during private setup, never as a reaction to a later focus loss.
            if not result.is_active():
                result.guard(False)
                current = self.active()
                require(
                    not current
                    or current.id == result.w.id
                    or any(
                        c.pid == self.pid(current) and c.poll() is None for c in self.children[:-1]
                    ),
                    "unrecognized client during private startup",
                )
                event = ClientMessage(
                    window=result.w.id,
                    client_type=self.d.intern_atom("_NET_ACTIVE_WINDOW"),
                    data=(32, [2, X.CurrentTime, 0, 0, 0]),
                )
                self.root.send_event(
                    event, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask
                )
                self.d.sync()
            wait_for(result.is_active, "focus for " + argv[0])
        result.guard(needs_input)
        return result


class Window:
    def __init__(self, desk, proc, window):
        self.desk = desk
        self.proc = proc
        self.w = window

    def is_active(self):
        active = self.desk.active()
        return (
            active
            and active.id == self.w.id
            and self.desk.top(self.desk.d.get_input_focus().focus) == self.w.id
        )

    def guard(self, foreground=True):
        self.desk.assert_private()
        require(
            self.proc in self.desk.children
            and self.proc.poll() is None
            and self.desk.server_proc.exists()
            and self.desk.pid(self.w) == self.proc.pid
            and self.w.get_attributes().map_state == X.IsViewable,
            "window no longer authorized or mapped",
        )
        if foreground and not self.is_active():
            raise FocusChanged("another window owns focus, refusing XTEST")

    def input_guard(self):
        require(not self.desk.read_only, "probe cannot send input")
        self.guard()

    def popup(self):
        def find():
            w = self.desk.active()
            if w and w.id != self.w.id and self.desk.pid(w) == self.proc.pid:
                child = Window(self.desk, self.proc, w)
                if child.is_active():
                    return child

        return wait_for(find, "same-process dialog")

    def title(self):
        return self.desk.names(self.w)

    def origin(self):
        p = self.desk.root.translate_coords(self.w, 0, 0)
        return p.x, p.y

    def image(self, file=None, foreground=True):
        self.guard(foreground)
        geo = self.w.get_geometry()
        require(geo.depth == 24 and 0 < geo.width * geo.height <= 5000000, "unexpected frame")
        data = self.w.get_image(0, 0, geo.width, geo.height, X.ZPixmap, 0xFFFFFFFF)
        image = Image.frombytes("RGB", (geo.width, geo.height), data.data, "raw", "BGRX")
        self.guard(foreground)
        if file:
            image.save(file)
        return image

    def _key(self, name):
        ks = XK.string_to_keysym(name)
        code = self.desk.d.keysym_to_keycode(ks)
        require(code and ks, "unsupported input key " + name)
        return code

    def chord(self, *keys):
        self.input_guard()
        d = self.desk.d
        codes = [self._key(k) for k in keys]
        for code in codes:
            xtest.fake_input(d, X.KeyPress, code)
        for code in reversed(codes):
            xtest.fake_input(d, X.KeyRelease, code)
        d.sync()

    def type_ascii(self, text, pause=0.025):
        require(
            text and all(ch in "abcdefghijklmnopqrstuvwxyz0123456789 \n-" for ch in text),
            "restricted XTEST input",
        )
        for ch in text:
            self.chord({" ": "space", "\n": "Return", "-": "minus"}.get(ch, ch))
            if pause:
                time.sleep(pause)

    def point(self, x, y):
        self.input_guard()
        geo = self.w.get_geometry()
        require(
            type(x) is int
            and type(y) is int
            and 1 <= x < geo.width - 1
            and 1 <= y < geo.height - 1,
            "outside approved window",
        )
        ox, oy = self.origin()
        screen = self.desk.d.screen()
        require(
            0 <= ox + x < screen.width_in_pixels and 0 <= oy + y < screen.height_in_pixels,
            "off screen",
        )
        return ox + x, oy + y

    def move(self, x, y):
        px, py = self.point(x, y)
        xtest.fake_input(self.desk.d, X.MotionNotify, x=px, y=py)
        self.desk.d.sync()
        self.pointer_inside(px, py)

    def pointer_inside(self, px, py):
        self.input_guard()
        point = self.desk.root.query_pointer()
        require((point.root_x, point.root_y) == (px, py), "target is offscreen")
        node = point.child
        for _ in range(12):
            if xid(node) == self.w.id:
                return
            if not hasattr(node, "query_pointer"):
                break
            node = node.query_pointer().child
        raise Stop("pointer covered or wrong window")

    def click(self, x, y, count=1):
        require(count in (1, 2), "only single/double click")
        self.move(x, y)
        ox, oy = self.origin()
        for i in range(count):
            self.pointer_inside(ox + x, oy + y)
            xtest.fake_input(self.desk.d, X.ButtonPress, 1)
            xtest.fake_input(self.desk.d, X.ButtonRelease, 1)
            self.desk.d.sync()
            if count == 2:
                time.sleep(0.06)

    def drag(self, x1, y1, x2, y2):
        self.point(x2, y2)
        self.move(x1, y1)
        d = self.desk.d
        time.sleep(0.06)
        self.pointer_inside(*self.point(x1, y1))
        xtest.fake_input(d, X.ButtonPress, 1)
        d.sync()
        try:
            for i in range(1, 23):
                self.move(round(x1 + (x2 - x1) * i / 22), round(y1 + (y2 - y1) * i / 22))
                time.sleep(0.016)
        finally:
            xtest.fake_input(d, X.ButtonRelease, 1)
            d.sync()


@contextlib.contextmanager
def session():
    desktop = Desktop()
    try:
        yield desktop
    finally:
        desktop.close()
