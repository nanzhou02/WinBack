"""Live Windows sessions bound to owner-selected panel slots.

No desktop enumeration or global input in the broker. Native scope calls bind
the panel epoch, window tree, selected root, control identity and foreground
policy again, including on the final dispatch.
"""

import base64
import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

from .native import WEIXIN_NEXT, WEIXIN_ROUTE, Refused, weixin_button

NAME = re.compile(r"[a-z][a-z0-9-]{0,39}")
TOKEN = re.compile(r"[a-f0-9]{32}")
FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.(?:txt|csv|tsv|md|json)")
PAGE = 80
COMMANDS = ("find", "replace", "new_window", "cancel")
ROLES = {
    "Edit": "text",
    "Document": "document",
    "ComboBox": "combo box",
    "Text": "label",
    "Button": "button",
    "RadioButton": "radio button",
    "TabItem": "page tab",
    "CheckBox": "check box",
    "ListItem": "list item",
    "MenuItem": "menu item",
    "TreeItem": "tree item",
    "Hyperlink": "link",
}
ACTIONS = {"invoke": "click", "select": "select", "toggle": "toggle", "read": "read", "set": "set"}


def require(condition, reason, *, uncertain=False):
    if not condition:
        raise Refused(reason, uncertain=uncertain)


def slots(items):
    registered = {}
    for item in items:
        alias, sep, slot = item.partition("=")
        slot = slot if sep else alias
        if (
            not NAME.fullmatch(alias)
            or not NAME.fullmatch(slot)
            or alias in registered
            or slot in registered.values()
        ):
            raise ValueError("expected distinct Windows NAME=SLOT registrations")
        registered[alias] = slot
    return registered


def targets(items):
    commands = {}
    for item in items:
        binding, _, label = item.partition("=")
        app, _, op = binding.partition(":")
        if (
            not NAME.fullmatch(app)
            or op not in COMMANDS
            or not label.strip()
            or len(label) > 160
            or not label.isprintable()
            or label.startswith("@")
            or op in commands.get(app, {})
        ):
            raise ValueError("expected unique APP:COMMAND=LABEL or APP:COMMAND=#AutomationId")
        commands.setdefault(app, {})[op] = label
    return commands


@dataclass
class Session:
    app: str
    slot: str
    session: str
    epoch: str = ""
    desktop: str = ""
    pid: int = 0
    selected: str = "root"
    startup_ref: str | None = None
    generation: int = 0
    salt: bytes = field(default_factory=lambda: secrets.token_bytes(32))
    keys: dict = field(default_factory=dict)
    handles: frozenset = frozenset()
    frame: tuple | None = None
    directory: Path | None = None

    def token(self, *items):
        data = json.dumps(items, sort_keys=True, ensure_ascii=False).encode()
        return hashlib.blake2s(data, key=self.salt, digest_size=16).hexdigest()

    def invalidate(self):
        self.keys.clear()
        self.frame = None
        self.generation += 1


@dataclass(frozen=True)
class Bound:
    session: str
    generation: int
    pin: str
    current: str
    route: str
    job: dict
    args: tuple
    key: str | None
    state: str | None
    provider: str | None


class Panels:
    def __init__(self, backend, root, grants, visual, shortcuts, exports, limit, commands):
        self.backend = backend
        self.root = Path(root).resolve()
        self.grants = dict(grants)
        if slots([f"{k}={v}" for k, v in grants.items()]) != grants:
            raise ValueError("invalid Windows slots")
        self.visual, self.shortcuts, self.exports = set(visual), set(shortcuts), set(exports)
        self.commands = targets([f"{a}:{k}={v}" for a, m in commands.items() for k, v in m.items()])
        if not (self.visual | self.shortcuts | self.exports) <= self.grants.keys():
            raise ValueError("each Windows permission needs an --allow-app registration")
        if not self.commands.keys() <= self.shortcuts or self.shortcuts != self.commands.keys():
            raise ValueError("Windows commands require both --shortcut-app and --command-target")
        if type(limit) is not int or not 1 <= limit <= 6:
            raise ValueError("expected 1 to 6 sessions")
        self.limit = limit
        self.instances = {}

    def status(self):
        return dict(
            allowed={
                name: dict(
                    slot=slot,
                    visual=name in self.visual,
                    commands=sorted(self.commands.get(name, {})),
                    export=name in self.exports,
                )
                for name, slot in self.grants.items()
            },
            max_sessions=self.limit,
            sessions=[
                dict(app=s.app, session=s.session, desktop=s.desktop)
                for s in self.instances.values()
            ],
            switch="logical only",
            export_method="new UTF-8 copy of one UIA document",
        )

    def _check(self, session):
        require(session in self.instances, "no matching Windows session")
        return self.instances[session]

    def _request(self, s, op, *args, pin="-", selected=None):
        writing = op == "run"
        row = self.backend._native(
            "--slot", s.slot, "scope", selected or s.selected, pin, op, *args
        )
        require(
            row.get("strictBackground") is True
            and row.get("version") == 1
            and row.get("session") in ("main", "child")
            and all(
                TOKEN.fullmatch(row.get(k, "")) for k in ("grant", "pin", "current", "selected")
            )
            and type(row.get("pid")) is int
            and row["pid"] > 0
            and (pin == "-" and op == "windows" or pin == row["pin"]),
            "rebuild Windows adapter or inspect the panel binding",
            uncertain=writing,
        )
        if s.epoch:
            require(
                (s.epoch, s.pid, s.desktop) == (row["grant"], row["pid"], row["session"]),
                "Windows panel expired, changed or reauthorized",
                uncertain=writing,
            )
        else:
            s.epoch, s.pid, s.desktop = row["grant"], row["pid"], row["session"]
        return row

    @staticmethod
    def _window_info(s, row):
        windows = row["windows"]
        require(1 <= len(windows) <= 16, "invalid authorized window count")
        refs = {w["key"]: s.token("window", w["key"]) for w in windows}
        parents = {w["key"]: w.get("parent") for w in windows}
        require(
            len(refs) == len(windows)
            and row["current"] in refs
            and row["selected"] in refs
            and parents[row["selected"]] is None,
            "unknown or duplicate window",
        )
        # The native command accepts one modal chain. Verify the entire chain
        # again before handing its contents to a model or selecting a target.
        node, branch = row["current"], set()
        while node != row["selected"]:
            require(
                node in parents and node not in branch and len(branch) < 4,
                "cyclic or disconnected Windows popup",
            )
            branch.add(node)
            node = parents[node]
        require(
            branch == {w["key"] for w in windows if w["dialog"]}
            and (not branch or row.get("followDialogs") is True)
            and (len(refs) - len(branch) == 1 or row.get("followWindows") is True),
            "unapproved windows or competing modal chains",
        )
        output = []
        for w in windows:
            parent = w.get("parent")
            require(
                TOKEN.fullmatch(w["key"])
                and (
                    (parent in refs and parent != w["key"] and w["modal"] and w["dialog"])
                    or (parent is None and not w["modal"] and not w["dialog"])
                ),
                "unbound Windows popup",
            )
            output.append(
                dict(
                    window_ref=refs[w["key"]],
                    title=w["title"],
                    active=w["key"] == row["current"],
                    parent_ref=refs.get(parent),
                    modal=w["modal"],
                    dialog=w["dialog"],
                )
            )
        current = next(w for w in windows if w["key"] == row["current"])
        return dict(
            app=s.app,
            session=s.session,
            pid=s.pid,
            desktop=s.desktop,
            binding=s.token("epoch", s.epoch),
            window=current["hwnd"],
            window_ref=refs[row["current"]],
            active_ref=refs[row["current"]],
            title=current["title"],
            windows=output,
            strict_background=True,
            foreground_fallback=False,
        )

    def _inventory(self, s):
        data = self._request(s, "windows")
        info = self._window_info(s, data)
        handles = frozenset(w["hwnd"] for w in data["windows"])
        require(
            len(handles) == len(data["windows"])
            and all(type(h) is int and h != 0 for h in handles),
            "ambiguous native window handles",
        )
        for peer in self.instances.values():
            if peer.slot != s.slot and peer.desktop == s.desktop and peer.pid == s.pid:
                require(handles.isdisjoint(peer.handles), "Windows panel grants overlap")
        s.handles = handles
        s.selected = data["selected"]
        return data, info

    def probe(self, app, label=None):
        require(app in self.grants, "unregistered panel")
        s = Session(app, self.grants[app], secrets.token_hex(16))
        row, _ = self._inventory(s)
        result = {
            k: row[k]
            for k in (
                "session",
                "canAct",
                "canSee",
                "canClick",
                "foreground",
                "strictBackground",
                "followWindows",
                "followDialogs",
                "followTitle",
            )
        }
        result.update(app=app, windows=len(row["windows"]), program=row["program"])
        if label is not None:
            controls = self._scan(s, row)
            result["match"] = [
                dict(name=c["name"], role=c["role"], actions=c["actions"])
                for _, c in controls
                if c["name"] == label
            ]
        return result

    def open(self, app, alongside=False, *, _complete=False):
        require(
            app in self.grants
            and (not self.instances or alongside)
            and len(self.instances) < self.limit
            and not any(s.app == app for s in self.instances.values()),
            "unknown or busy panel, missing alongside:true or reached session limit",
        )
        sid = secrets.token_hex(16)
        s = self.instances[sid] = Session(app, self.grants[app], sid)
        try:
            result = self.observe(sid, _complete=_complete)
            if len(result["windows"]) == 1:
                s.startup_ref = result["window_ref"]
            return result
        except Exception:
            self.instances.pop(sid, None)
            raise

    def close(self, session=None):
        for sid in [session] if session else list(self.instances):
            self._check(sid).invalidate()
            self.instances.pop(sid)
        return dict(closed=True, application_closed=False)

    def windows(self, session):
        return self._inventory(self._check(session))[1]

    def _scan(self, s, row):
        result = self._request(s, "scan", pin=row["pin"])["result"]
        controls = []
        known = set()
        for raw in result["controls"]:
            key = raw["key"]
            require(
                re.fullmatch("[0-9a-f]{20}", key) and key not in known, "ambiguous UIA identity"
            )
            known.add(key)
            if raw["offscreen"]:
                continue
            ref = s.token("control", s.generation, row["pin"], raw)
            control = dict(
                ref=ref,
                role=ROLES.get(raw["type"], raw["type"].lower()),
                name=raw["name"],
                automation_id=raw["id"],
                enabled=raw["enabled"],
                visible=True,
                actions=[ACTIONS[a] for a in raw["actions"]],
            )
            if "read" in control["actions"]:
                control["multiline"] = raw.get("multiline", False)
            if "toggle" in control["actions"] or raw["type"] == "CheckBox" and raw.get("state"):
                control["checked"] = {"On": True, "Off": False}.get(raw.get("state"))
            if "select" in control["actions"]:
                control["selected"] = raw.get("state") == "selected"
            controls.append((raw, control))
        return controls

    def _read(self, s, row, key):
        value = self._request(s, "read", key, pin=row["pin"])["result"]["text"]
        require(isinstance(value, str) and len(value) <= 65536, "incomplete UIA text")
        return value

    def observe(self, session, ref=None, visual=False, offset=0, *, _complete=False):
        # The native adapter bounds and validates a single UIA scan. Keep
        # unfiltered rows in the broker when checking a whole-view predicate.
        require(not _complete or (not offset and not visual and ref is None), "invalid full scan")
        s = self._check(session)
        if ref is not None:
            require(
                not visual and not offset and ref in s.keys, "expired control or incompatible read"
            )
            pin, key, window_ref = s.keys[ref]
            value = self._read(s, dict(pin=pin), key)
            return dict(
                app=s.app,
                session=s.session,
                window_ref=window_ref,
                text=value,
                strict_background=True,
                foreground_fallback=False,
            )
        row, info = self._inventory(s)
        controls = self._scan(s, row)
        page = controls if _complete else controls[offset : offset + PAGE]
        # Keep all pages in the current unchanged inventory.
        s.keys = {k: v for k, v in s.keys.items() if v[0] == row["pin"]}
        for raw, control in page:
            if "read" in control["actions"]:
                s.keys[control["ref"]] = (row["pin"], raw["key"], info["window_ref"])
        info.update(
            controls=[item for raw, item in page],
            semantic=bool(controls),
            uia=True,
            visible=len(controls),
            next_offset=offset + PAGE if not _complete and offset + PAGE < len(controls) else None,
            visual_allowed=s.app in self.visual and row["canSee"],
            can_act=row["canAct"],
            foreground=row["foreground"],
            can_switch=row["followWindows"],
        )
        if visual:
            require(info["visual_allowed"], "panel and application visual permission required")
            image = self._request(s, "image", pin=row["pin"])["result"]
            png = base64.b64decode(image["png"], validate=True)
            require(
                png.startswith(b"\x89PNG\r\n\x1a\n")
                and len(png) <= 3200000
                and hashlib.sha256(png).hexdigest()[:32] == image["frame"],
                "inconsistent Windows preview",
            )
            words = [
                dict(
                    word=w["text"], box=[w[k] for k in ("x", "y", "w", "h")], provider="Windows OCR"
                )
                for w in image["words"]
            ]
            info.update(
                _png=image["png"], size=[image["width"], image["height"]], stable=True, ocr=words
            )
            if s.desktop == "child" and row["canClick"]:
                token = secrets.token_hex(16)
                s.frame = token, row["pin"], image["frame"]
                info["frame"] = token
        return info

    @staticmethod
    def _shape(job, *fields):
        require(
            set(job) - {"session", "window_ref", "op"} == set(fields),
            "invalid Windows intent parameters",
        )

    @staticmethod
    def _destination(s, row, target):
        require(not any(w["dialog"] for w in row["windows"]), "switch blocked by a Windows dialog")
        hits = [
            w["key"]
            for w in row["windows"]
            if s.token("window", w["key"]) == target and w["key"] != row["current"]
        ]
        require(len(hits) == 1, "need a different window in this panel")
        return hits[0]

    def _copy_source(self, s, row, job):
        name = job["filename"]
        require(
            s.app in self.exports
            and FILE.fullmatch(name)
            and name.split(".")[0].upper()
            not in {
                "CON",
                "PRN",
                "AUX",
                "NUL",
                *(f"{base}{n}" for base in ("COM", "LPT") for n in range(10)),
            }
            and not any(w["dialog"] for w in row["windows"]),
            "invalid or unauthorized Windows export",
        )
        readable = [
            (raw["key"], c)
            for raw, c in self._scan(s, row)
            if "read" in c["actions"] and c["enabled"]
        ]
        candidates = [key for key, c in readable if c.get("multiline")]
        if not candidates and len(readable) == 1 and readable[0][1]["role"] == "text":
            # WPF TextBox may expose only its parent HWND. Require actual
            # multiline content before treating it as a document.
            key = readable[0][0]
            if "\n" in self._read(s, row, key):
                candidates.append(key)
        require(len(candidates) == 1, "need one readable multiline UIA document")
        body = self._read(s, row, candidates[0]).encode("utf-8")
        require(
            0 < len(body) <= 262144 and hashlib.sha256(body).hexdigest() == job["sha256"],
            "UIA document differs from the requested content",
        )
        if s.directory is not None:
            require(not os.path.lexists(s.directory / name), "export already exists")
        return candidates[0], body

    def _resolve(self, s, row, job):
        op = job["op"]
        require(
            op in {"click", "select", "toggle", "set", "point", "drag", "command"},
            "unsupported Windows operation",
        )
        action = op
        control = None
        raw = None
        if op in ("point", "drag"):
            self._shape(job, "frame", "start", *(["finish"] if op == "drag" else []))
            require(
                s.app in self.visual
                and s.frame
                and s.frame[:2] == (job["frame"], row["pin"])
                and row["session"] == "child"
                and row["canClick"]
                and not any(w["dialog"] for w in row["windows"]),
                "coordinate input needs a current authorized child preview",
            )
            require(job.get("finish") != job["start"], "choose a different destination")
            label = ",".join(map(str, job["start"] + job.get("finish", []))) + "@" + s.frame[2]
        else:
            if op == "command":
                self._shape(job, "command")
                cmd = job["command"]
                target = self.commands.get(s.app, {}).get(cmd)
                require(
                    target
                    and (cmd != "new_window" or row["followWindows"])
                    and (cmd == "cancel") == any(w["dialog"] for w in row["windows"]),
                    "no approved UIA command for this window",
                )
                action = "click"
                selector = "target"
            else:
                selector = "ref" if "ref" in job else "target"
                self._shape(job, selector, *(["text"] if op == "set" else []))
                target = job[selector]
                if op == "set":
                    text = job["text"]
                    require(
                        len(text.encode("utf-16-le")) <= 20000
                        and all(ch in "\n\t" or ch.isprintable() for ch in text),
                        "invalid Windows field value",
                    )
            by_id = selector == "target" and target.startswith("#")
            field = "automation_id" if by_id else "name" if selector == "target" else "ref"
            wanted = target[1:] if by_id else target
            controls = self._scan(s, row)
            hits = [(r, c) for r, c in controls if c[field] == wanted]
            require(
                wanted and len(hits) <= 1 and not wanted.endswith("…"),
                "ambiguous or clipped Windows target",
            )
            if hits:
                raw, control = hits[0]
                if op == "click":
                    action = next(
                        (a for a in ("select", "toggle", "click") if a in control["actions"]),
                        "click",
                    )
                require(
                    control["enabled"]
                    and action in control["actions"]
                    and not (action == "select" and control.get("selected"))
                    and not (action == "toggle" and control.get("checked") is None),
                    "Windows control disabled, already selected or unsupported",
                )
                label = "@" + raw["key"]
            else:
                require(
                    op == "click"
                    and selector == "target"
                    and not by_id
                    and not target.startswith("@")
                    and s.app in self.visual
                    and row["canSee"]
                    and not any(w["dialog"] for w in row["windows"]),
                    "no unique approved Windows control",
                )
                label = target
        require(
            row["canAct"] and row["foreground"]["allowed"],
            "target no longer in the background or panel read-only",
        )
        proposal = self._request(s, "auto", action, label, pin=row["pin"])["result"]
        self.backend._check(row, proposal["route"], proposal["session"])
        native_edit = raw and raw.get("nativeEdit") is True and action == "set"
        if native_edit:
            require(
                raw["type"] in ("Document", "Edit")
                and raw.get("multiline") is True
                and not any(w["dialog"] for w in row["windows"]),
                "invalid Windows multiline control",
            )
        expected = "win32-edit" if native_edit else "uia"
        if raw and raw.get("weixinPage") is not None:
            expected = WEIXIN_ROUTE
            require(
                op == action == "click"
                and row["program"] == "Weixin"
                and not any(w["dialog"] for w in row["windows"])
                and weixin_button(raw, raw["weixinPage"])
                and weixin_button(proposal.get("control"), raw["weixinPage"])
                and proposal["control"]["name"] == raw["name"],
                "invalid Weixin navigation target",
            )
        require(
            proposal.get("operation") == action
            and proposal.get("target") == label
            and proposal.get("ticket")
            and (
                (
                    raw
                    and proposal["route"] == expected
                    and proposal.get("control", {}).get("key") == raw["key"]
                )
                or (
                    not raw
                    and s.app in self.visual
                    and proposal["route"]
                    in {
                        "point": ("child-image",),
                        "drag": ("child-drag",),
                        "click": ("ocr-uia", "child-ocr"),
                    }.get(op, ())
                )
            ),
            "unapproved or mismatched Windows plan",
        )
        args = (action, label, proposal["ticket"])
        if action == "set":
            args += (job["text"],)
        return proposal["route"], args, raw, control, self.backend._provider(proposal, action)

    def prepare(self, job):
        s = self._check(job["session"])
        row, info = self._inventory(s)
        op = job["op"]
        require(
            job.get("window_ref") == info["window_ref"]
            or (
                "window_ref" not in job
                and len(info["windows"]) == 1
                and not info["windows"][0]["dialog"]
            ),
            "supply the current window reference",
        )
        args = ()
        key = state = provider = None
        control = None
        if op == "switch":
            self._shape(job, "destination")
            route = "logical window"
            key = self._destination(s, row, job["destination"])
        elif op == "collect":
            self._shape(job, "filename", "sha256")
            route = "verified UIA copy"
            key, _ = self._copy_source(s, row, job)
        else:
            route, args, raw, control, provider = self._resolve(s, row, job)
            if raw:
                key, state = raw["key"], raw.get("state")
                if route == WEIXIN_ROUTE:
                    state = raw["weixinPage"]
        plan = dict(
            info,
            op=op,
            action=args[0] if args and op != "command" else op,
            route=route,
            submitted=False,
        )
        if control:
            plan["control"] = control
        if provider:
            plan["provider"] = provider
        for k in ("command", "destination", "filename", "sha256", "target", "start", "finish"):
            if k in job:
                plan[k] = job[k]
        if "text" in job:
            plan["characters"] = len(job["text"])
        return plan, Bound(
            s.session,
            s.generation,
            row["pin"],
            row["current"],
            route,
            job,
            args,
            key,
            state,
            provider,
        )

    def _verify_weixin(self, s, binding, result):
        # Independently re-read the authorized window. A successfully
        # dispatched message does not establish that the page changed.
        page = WEIXIN_NEXT[binding.state]
        require(
            result.get("verified") is True and result.get("page") == page,
            "Weixin did not confirm the expected page",
        )
        row, _ = self._inventory(s)
        require(
            row["current"] == binding.current
            and row["pin"] == binding.pin
            and row["program"] == "Weixin"
            and row["foreground"]["allowed"],
            "Weixin window changed before verification",
        )
        controls = [r for r, _ in self._scan(s, row)]
        require(
            not any(r["key"] == binding.key for r in controls)
            and sum(weixin_button(r, page) for r in controls) == 1
            and sum(bool(r.get("weixinPage")) for r in controls) == 1,
            "Weixin page change was not observed",
        )
        return page

    def _verify_write(self, s, binding):
        action = binding.args[0]
        deadline = time.monotonic() + 4
        while True:
            row, _ = self._inventory(s)
            require(
                row["current"] == binding.current,
                "UIA target changed before verification",
                uncertain=True,
            )
            hits = [r for r, _ in self._scan(s, row) if r["key"] == binding.key]
            require(len(hits) == 1, "UIA identity changed after submission", uncertain=True)
            raw = hits[0]
            if action == "set":
                ok = self._read(s, row, binding.key) == binding.job["text"]
            elif action == "toggle":
                ok = raw["state"] == {"On": "Off", "Off": "On"}.get(binding.state)
            else:
                ok = raw["state"] == "selected"
            if ok:
                return True
            require(
                time.monotonic() < deadline,
                "UIA readback did not match; inspect manually",
                uncertain=True,
            )
            time.sleep(0.12)

    def _new_window(self, s, before):
        existing = {w["key"] for w in before["windows"]}
        deadline = time.monotonic() + 6
        while True:
            row, _ = self._inventory(s)
            current = {w["key"] for w in row["windows"]}
            require(
                not any(w["modal"] for w in row["windows"])
                and existing <= current
                and len(current - existing) <= 1,
                "unexpected Windows dialog or ambiguous new window",
                uncertain=True,
            )
            if current != existing:
                s.selected = next(iter(current - existing))
                return
            require(time.monotonic() < deadline, "new window not observed", uncertain=True)
            time.sleep(0.12)

    def _export(self, s, row, binding):
        job = binding.job
        key, body = self._copy_source(s, row, job)
        require(key == binding.key, "document control changed before export")
        if s.directory is None:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            s.directory = Path(tempfile.mkdtemp(prefix="panel-", dir=self.root))
        path = s.directory / job["filename"]
        try:
            with path.open("xb") as output:
                output.write(body)
            require(path.read_bytes() == body, "export content changed", uncertain=True)
        except FileExistsError as exc:
            raise Refused("refusing to replace an existing file") from exc
        except OSError as exc:
            raise Refused(
                "Windows export failed; inspect the output folder", uncertain=True
            ) from exc
        return dict(file=str(path), sha256=job["sha256"], bytes=len(body))

    def execute(self, binding):
        s = self._check(binding.session)
        job = binding.job
        op = job["op"]
        row, info = self._inventory(s)
        require(
            s.generation == binding.generation
            and row["pin"] == binding.pin
            and row["current"] == binding.current,
            "stale Windows intent; inspect again",
        )
        s.invalidate()
        extra = {}
        verified = False
        action = op
        if op == "switch":
            dest = self._destination(s, row, job["destination"])
            require(dest == binding.key, "destination changed")
            selected = self._request(s, "windows", selected=dest)
            require(
                selected["current"] == dest and selected["windows"] == row["windows"],
                "Windows selection changed",
            )
            s.selected = dest
            verified = True
        elif op == "collect":
            extra = self._export(s, row, binding)
            verified = True
        else:
            self.backend._check(row, binding.route, s.desktop)
            reply = self._request(s, "run", *binding.args, pin=binding.pin)
            result = reply["result"]
            require(
                result.get("submitted") is True
                and result.get("session") == s.desktop
                and result.get("route") == binding.route
                and result.get("provider") == binding.provider
                and reply["foreground"]["allowed"],
                "uncertain Windows submission; do not replay",
                uncertain=True,
            )
            try:
                if op == "command":
                    extra["command"] = job["command"]
                    if job["command"] == "new_window":
                        self._new_window(s, row)
                else:
                    action = binding.args[0]
                    if binding.route == WEIXIN_ROUTE:
                        extra["page"] = self._verify_weixin(s, binding, result)
                        verified = True
                    elif action in ("set", "select", "toggle"):
                        verified = self._verify_write(s, binding)
            except Refused as exc:
                raise Refused(exc.reason, uncertain=True) from exc
        if binding.provider:
            extra["provider"] = binding.provider
        info.update(
            op=op,
            action=action,
            submitted=True,
            verified=verified,
            route=binding.route,
            time_ns=time.monotonic_ns(),
            **extra,
        )
        return dict(
            result=info,
            submitted=True,
            verified=verified,
            next="Observe the approved UI. Do not replay an uncertain operation.",
        )
