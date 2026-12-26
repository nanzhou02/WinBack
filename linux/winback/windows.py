"""Route a live session only among top levels of its own private child process."""

import hashlib
import os
import re
import secrets
import stat
import time
from pathlib import Path

from Xlib import X, error
from Xlib.protocol.event import ClientMessage

from . import controls
from .desktop import FocusChanged, Stop, Window, require, wait_for, xid
from .live import Live, matching

# These accelerators are local owner opt-ins, never arbitrary input sequences.
COMMANDS = {
    "new_window": ("Control_L", "Shift_L", "n"),
    "save_as": ("Control_L", "Shift_L", "s"),
    "find": ("Control_L", "f"),
    "replace": ("Control_L", "h"),
    "cancel": ("Escape",),
}
DOCUMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.(?:txt|csv|tsv|md|json)")
MAX_DOCUMENT = 256 * 1024


def saved_document(filename, expected):
    """Read only. A missing or not-yet-complete document is not a verified export."""
    require(
        DOCUMENT.fullmatch(filename) and re.fullmatch(r"[0-9a-f]{64}", expected),
        "invalid export name or digest",
    )
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        with os.fdopen(os.open(Path.home() / filename, flags), "rb") as f:
            info = os.fstat(f.fileno())
            require(
                stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1
                and info.st_uid == os.getuid()
                and info.st_size <= MAX_DOCUMENT,
                "expected a new private text file",
            )
            body = f.read(MAX_DOCUMENT + 1)
        if not body or len(body) != info.st_size or hashlib.sha256(body).hexdigest() != expected:
            return None
        body.decode("utf-8")
        return body
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as exc:
        raise Stop("unable to verify saved document") from exc


def collect(out, filename, expected):
    """Preserve a newly saved document only if it matches the caller's expected bytes."""
    body = saved_document(filename, expected)
    require(body is not None, "saved file differs from expected UTF-8 text")
    try:
        with (out / filename).open("xb") as dest:
            dest.write(body)
    except (OSError, UnicodeError) as exc:
        raise Stop("unable to collect saved document without overwriting") from exc
    return dict(file=str(out / filename), sha256=expected, bytes=len(body))


def check_tree(windows):
    """Require a single private focus and an unbroken, acyclic parent chain."""
    active = [i for i, row in windows.items() if row["active"]]
    require(len(active) == 1, "no unique active private window")
    for wid, row in windows.items():
        seen = {wid}
        parent = row["parent"]
        while parent:
            require(parent in windows and parent not in seen, "unbound or cyclic popup owner")
            seen.add(parent)
            parent = windows[parent]["parent"]
        if row["modal"] and not row["parent"]:
            require(len(windows) == 1, "unowned modal window")
    chain = set()
    current = active[0]
    while current:
        chain.add(current)
        current = windows[current]["parent"]
    require(
        all(not row["modal"] or wid in chain for wid, row in windows.items()),
        "another modal window is blocking input",
    )
    return active[0]


class Windows:
    def __init__(self, window, out):
        self.desk, self.proc, self.out = window.desk, window.proc, out
        self.desk.root.change_attributes(event_mask=X.SubstructureNotifyMask)
        self.desk.d.sync()
        self.refs = {window.w.id: secrets.token_hex(16)}
        self.launch_identity = (self.refs[window.w.id], window.title())
        self.stamp = None
        self.current = None
        self.pending = None
        self.bridge_seen = False

    def _event_guard(self):
        d = self.desk.d
        d.sync()
        while d.pending_events():
            e = d.next_event()
            if e.type in (X.UnmapNotify, X.DestroyNotify):
                self.refs.pop(xid(e.window), None)

    def _inventory(self):
        desk = self.desk
        desk.assert_private()
        require(self.proc in desk.children and self.proc.poll() is None, "application has exited")
        self._event_guard()
        records = {}
        ids = desk.prop(desk.root, "_NET_CLIENT_LIST")
        require(0 < len(ids) <= 32, "unavailable or too many private windows")
        for raw in ids:
            wid = int(raw)
            w = desk.d.create_resource_object("window", wid)
            if w.get_attributes().map_state != X.IsViewable:
                continue
            require(desk.pid(w) == self.proc.pid, "unapproved client on the private display")
            # Reparenting WMs can hide client unmaps from the root's event mask.
            w.change_attributes(event_mask=X.StructureNotifyMask)
            window = Window(desk, self.proc, w)
            kinds = desk.prop(w, "_NET_WM_WINDOW_TYPE")
            states = desk.prop(w, "_NET_WM_STATE")
            modal = desk.d.intern_atom("_NET_WM_STATE_MODAL") in states
            parent = xid(w.get_wm_transient_for()) or None
            dialog = (
                modal
                or parent is not None
                or desk.d.intern_atom("_NET_WM_WINDOW_TYPE_DIALOG") in kinds
            )
            records[wid] = dict(
                parent=parent,
                modal=modal,
                dialog=dialog,
                active=bool(window.is_active()),
                title=window.title(),
                window=window,
            )
        active = check_tree(records)
        self.refs = {wid: self.refs.get(wid) or secrets.token_hex(16) for wid in records}
        data = []
        for wid, row in records.items():
            data.append(
                dict(
                    window_ref=self.refs[wid],
                    title=row["title"][:240],
                    active=row["active"],
                    modal=row["modal"],
                    dialog=row["dialog"],
                    parent_ref=self.refs.get(row["parent"]),
                )
            )
        stamp = tuple(
            sorted(
                (
                    self.refs[i],
                    row["title"],
                    row["parent"],
                    row["modal"],
                    row["dialog"],
                    row["active"],
                )
                for i, row in records.items()
            )
        )
        if stamp != self.stamp:
            self.pending = None
            win = records[active]["window"]
            win.scoped = True
            win.owned_modal = bool(records[active]["modal"] and records[active]["parent"])
            self.current = Live(win, self.out)
            self.current.seen_bridge = self.bridge_seen
            self.stamp = stamp
        self.current.window.guard()
        return dict(active_ref=self.refs[active], windows=data), records, active

    def _refresh(self, wait=False):
        deadline = time.monotonic() + (1.2 if wait else 0)
        while True:
            try:
                return self._inventory()
            except (Stop, error.BadWindow, error.BadDrawable) as exc:
                self.pending = None
                self.stamp = None
                if time.monotonic() >= deadline:
                    raise Stop(str(exc) if isinstance(exc, Stop) else "window disappeared") from exc
                time.sleep(0.045)

    def _extra(self, job, request, records, active):
        op = job["op"]
        row = records[active]
        if op == "switch":
            require(
                set(job) == {"op", "destination"}
                and not row["dialog"]
                and not any(r["modal"] for r in records.values()),
                "switch blocked by popup or invalid parameters",
            )
            dst = next((i for i, t in self.refs.items() if t == job["destination"]), None)
            require(
                dst is not None and dst != active and not records[dst]["dialog"],
                "need a different normal window in this session",
            )
            records[dst]["window"].guard(False)
            return "private window manager", dict(
                destination=job["destination"], title=records[dst]["title"][:240]
            )
        if op == "type":
            require(
                request.get("shortcuts") is True
                and set(job) == {"op", "ref", "text"}
                and re.fullmatch("[a-z0-9 -]{1,64}", job["text"]),
                "private typing is limited to a short non-sensitive value",
            )
            app, rows = self.current._scan()
            entry = matching(rows, job, self.current.key)
            controls.focused_input(self.current.window, app, entry, job["text"], submit=False)
            return "XTEST", dict(characters=len(job["text"]))
        if op == "command":
            require(
                request.get("shortcuts") is True
                and set(job) == {"op", "command"}
                and job["command"] in COMMANDS,
                "shortcut not authorized",
            )
            require(
                row["dialog"] == (job["command"] == "cancel"),
                "shortcut not available for this window",
            )
            self.current._scan()
            return "XTEST", dict(command=job["command"])
        require(
            request.get("export") is True
            and op == "collect"
            and set(job) == {"op", "filename", "sha256"}
            and DOCUMENT.fullmatch(job["filename"])
            and re.fullmatch("[a-f0-9]{64}", job["sha256"])
            and not row["dialog"],
            "document export not authorized",
        )
        require(not (self.out / job["filename"]).exists(), "export already exists")
        return "verified file", dict(filename=job["filename"], sha256=job["sha256"])

    def _execute_extra(self, job, request, records, active):
        route, fields = self._extra(job, request, records, active)
        win = records[active]["window"]
        win.guard()
        old_key = self.current.key
        self.current._invalidate()
        self.current.pending = None
        if job["op"] == "switch":
            dst = next(i for i, t in self.refs.items() if t == job["destination"])
            other = records[dst]["window"]
            event = ClientMessage(
                window=dst,
                client_type=self.desk.d.intern_atom("_NET_ACTIVE_WINDOW"),
                data=(32, [2, X.CurrentTime, active, 0, 0]),
            )
            self.desk.root.send_event(
                event, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask
            )
            self.desk.d.sync()
            wait_for(other.is_active, "private window switch", timeout=2)
            other.guard()
            require(self._refresh()[0]["active_ref"] == job["destination"], "switch target changed")
        elif job["op"] in ("command", "type"):
            if job["op"] == "command":
                win.chord(*COMMANDS[job["command"]])
            else:
                app, rows = self.current._scan()
                entry = matching(rows, job, old_key)
                controls.focused_input(self.current.window, app, entry, job["text"], submit=True)
            fields.update(
                evidence=dict(private_display=self.desk.name, focused_window=active, xtest=True)
            )
        else:
            fields.update(collect(self.out, job["filename"], job["sha256"]))
        return dict(
            op=job["op"],
            action=job["op"],
            route=route,
            window=active,
            submitted=True,
            verified=job["op"] != "command",
            time_ns=time.monotonic_ns(),
            **fields,
        )

    def handle(self, request):
        command = request["command"]
        info, records, active = self._refresh(command in ("observe", "windows"))
        current = info["active_ref"]
        if command == "windows":
            return info
        if command == "saved":
            require(
                request.get("export") is True
                and current == request.get("window_ref")
                and not records[active]["dialog"],
                "unexpected window during export verification",
            )
            body = saved_document(request.get("filename", ""), request.get("sha256", ""))
            return dict(ready=body is not None)
        if command == "destination":
            name = request.get("filename", "")
            require(
                request.get("export") is True and DOCUMENT.fullmatch(name),
                "missing private document grant",
            )
            dest = Path.home() / name
            require(
                not os.path.lexists(dest) and not os.path.lexists(self.out / name),
                "document name already used; no overwrite",
            )
            return {"destination": str(dest)}
        if command == "plan":
            self.pending = None
            job = dict(request["job"])
            ref = job.pop("window_ref", None)
            # Older single-window clients also target settings utilities whose
            # main window advertises DIALOG. Retain only the exact launch identity.
            row = records[active]
            startup_dialog = (
                len(records) == 1
                and row["dialog"]
                and not row["modal"]
                and not row["parent"]
                and (current, row["title"]) == self.launch_identity
            )
            if ref is not None or len(records) > 1 or (row["dialog"] and not startup_dialog):
                require(
                    ref == current,
                    "window changed or popup active; observe and supply the current window_ref",
                )
            if job["op"] in ("command", "switch", "collect", "type"):
                route, fields = self._extra(job, request, records, active)
                nonce = secrets.token_hex(16)
                result = dict(
                    op=job["op"],
                    action=job["op"],
                    route=route,
                    window=active,
                    _nonce=nonce,
                    submitted=False,
                    **fields,
                )
                extra = job
            else:
                result = self._delegate(dict(request, job=job))
                nonce = result["_nonce"]
                extra = None
            self.pending = (nonce, time.monotonic() + 60, extra)
            return dict(result, window_ref=current)
        if command == "execute":
            pending, self.pending = self.pending, None
            require(
                pending and pending[0] == request["nonce"] and time.monotonic() < pending[1],
                "window set changed or intent expired; inspect before continuing",
            )
            if pending[2] is not None:
                result = self._execute_extra(pending[2], request, records, active)
            else:
                result = self._delegate(request)
            return dict(result, window_ref=current)
        if command == "observe":
            # An editor may publish an owned modal between enumeration and
            # AT-SPI traversal. Only a fresh scan can follow this transition.
            # Never retry a read by old control ref, a plan, or a submission.
            for _ in range(3):
                try:
                    result = self._delegate(request)
                except (FocusChanged, error.BadWindow, error.BadDrawable):
                    result = None
                except controls.InspectionInterrupted:
                    # A rebuilding GTK tree can invalidate a node during traversal.
                    # Don't let a provider disappearing turn into visual access.
                    self.bridge_seen = self.current.seen_bridge = True
                    time.sleep(0.09)
                    result = None
                fresh, _, _ = self._refresh(True)
                if result is not None and info == fresh:
                    return dict(result, **info, window_ref=info["active_ref"])
                info = fresh
            raise Stop("window did not settle during observation")
        result = self._delegate(request)
        if command == "read":
            result["window_ref"] = current
        return result

    def _delegate(self, request):
        try:
            return self.current.handle(request)
        finally:
            self.bridge_seen |= self.current.seen_bridge
