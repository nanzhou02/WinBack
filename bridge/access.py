"""Owner limits and per-goal narrowing at the MCP boundary, before model projection."""

import copy
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from .native import Refused
from .verification import obj, text
from .windows_live import ACTIONS, ROLES

# A selector is an exact UIA id, or an exact role/name pair (including an
# intentionally empty accessible name). A transient control index is not a grant.
SELECTOR = {
    "oneOf": [
        obj({"automation_id": text(160)}, "automation_id"),
        obj({"role": text(60), "name": text(160, 0)}, "role", "name"),
    ]
}
FIELDS = dict(type="array", items=SELECTOR, uniqueItems=True, maxItems=32)
LABELS = dict(type="array", items=text(), uniqueItems=True, maxItems=32)
POLICY = obj(dict(read_fields=FIELDS, edit_fields=FIELDS, targets=LABELS, confirm=LABELS))


def load_policy(path, backend):
    if not path:
        return {}

    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("duplicate policy key")
        return dict(pairs)

    with Path(path).open("rb") as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError("policy file too large")
    policies = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique)
    aliases = set(backend.live.grants) or ({"main"} if backend.platform == "windows" else set())
    if not isinstance(policies, dict) or not policies or set(policies) != aliases:
        raise ValueError("provide exactly one local policy for each registered application")
    for policy in policies.values():
        if not Draft202012Validator(POLICY).is_valid(policy):
            raise ValueError("invalid application policy")
    return policies


def check_scope(entry):
    if not ("read_fields" in entry or "edit_fields" in entry):
        return
    if (entry.get("read_fields") and not entry.get("read")) or (
        entry.get("edit_fields") and not entry.get("edit")
    ):
        raise Refused("field lists require matching read or edit permission")
    if any(
        entry.get(k)
        for k in ("visual", "preview", "switch", "dialogs", "primary_dialog", "commands", "export")
    ):
        raise Refused(
            "field-scoped work requires one semantic window without images, extensions or exports"
        )


def normal(c):
    """Normalize classic single-panel scan rows without exposing an action ticket."""
    if "key" not in c:
        return c
    role = c["type"]
    row = dict(
        name=c["name"],
        role=ROLES.get(role, role.lower()),
        automation_id=c["id"],
        enabled=c["enabled"],
        visible=not c["offscreen"],
        ref=c["key"],
        multiline=c.get("multiline", False),
        actions=[ACTIONS[a] for a in c["actions"]],
    )
    if "toggle" in row["actions"]:
        row["checked"] = {"On": True, "Off": False}.get(c.get("state"))
    if "select" in row["actions"]:
        row["selected"] = {"selected": True, "unselected": False}.get(c.get("state"))
    return row


def stripped(data):
    # Build a positive projection rather than trusting absence of sensitive
    # attributes, including on inventory and execution replies.
    keep = (
        "ok",
        "app",
        "session",
        "pid",
        "server_pid",
        "display",
        "window",
        "window_ref",
        "desktop",
        "binding",
        "active_ref",
        "canAct",
        "can_act",
        "foreground",
        "strict_background",
        "foreground_fallback",
        "atspi",
        "uia",
        "semantic",
        "op",
        "action",
        "operation",
        "route",
        "submitted",
        "verified",
        "provider",
        "time_ns",
        "page",
        "characters",
        "ref",
        "partial",
        "skipped",
        "next_offset",
    )
    result = {k: data[k] for k in keep if k in data}
    if "title" in data:
        result["title"] = ""
    if "windows" in data:
        result["windows"] = [
            dict(
                {
                    k: w[k]
                    for k in ("window_ref", "parent_ref", "active", "modal", "dialog", "hwnd")
                    if k in w
                },
                title="",
            )
            for w in data["windows"]
        ]
    return result


def permit(rows, selectors):
    refs = set()
    for selector in selectors:
        matches = [r for r in rows if all(r.get(k) == v for k, v in selector.items())]
        if len(matches) > 1 or any(
            len(r.get(k, "")) >= 160 or r.get(k, "").endswith("…")
            for r in matches
            for k in selector
        ):
            raise Refused("non-unique or truncated field permission")
        if matches:
            refs.add(matches[0]["ref"])
    return refs


def project(snapshot, rules):
    """Deny side channels such as labels, unrelated titles, images and unscoped actions."""
    if not rules:
        return snapshot
    if (
        snapshot.get("partial")
        or snapshot.get("skipped")
        or snapshot.get("next_offset") is not None
        or (
            "windows" in snapshot
            and (
                len(snapshot["windows"]) != 1
                or any(w.get("modal") or w.get("dialog") for w in snapshot["windows"])
            )
        )
    ):
        raise Refused("field permissions need a complete, unambiguous single window")
    controls = snapshot["controls"]
    rows = [normal(c) for c in controls]
    refs = {r["ref"] for r in rows}
    if len(refs) != len(rows):
        raise Refused("ambiguous field identities")
    read, edit, buttons = refs.copy(), refs.copy(), refs.copy()
    for rule in rules:
        read &= permit(rows, rule.get("read_fields", []))
        edit &= permit(rows, rule.get("edit_fields", []))
        buttons &= permit(
            [r for r in rows if set(r["actions"]) & {"click", "select", "toggle"}],
            [{"name": n} for n in rule.get("targets", [])],
        )
    result = stripped(snapshot)
    safe = []
    for native, row in zip(controls, rows):
        ref = row["ref"]
        if not row["visible"] or ref not in read | edit | buttons:
            continue
        actions = set()
        if ref in read:
            actions.add("read")
        if ref in edit:
            actions.add("set")
        if ref in buttons:
            actions.update(("click", "select", "toggle"))
        # A write-only control can put its current value in its accessible name.
        item = {
            k: native[k]
            for k in (
                "name",
                "role",
                "ref",
                "key",
                "id",
                "type",
                "enabled",
                "offscreen",
                "visible",
                "multiline",
                "automation_id",
                "checked",
                "selected",
                "state",
                "weixinPage",
            )
            if k in native
        }
        item["actions"] = [a for a in native["actions"] if ACTIONS.get(a, a) in actions]
        if ref not in read and ref not in buttons:
            item["name"] = ""
            for k in ("state", "checked", "selected"):
                item.pop(k, None)
        safe.append(item)
    result.update(controls=safe, visible=len(safe), visual_allowed=False, field_limited=True)
    return result


class Access:
    def __init__(self, service, policies=None):
        self.service = service
        self.backend = service.backend
        self.live = service.backend.live
        self.policies = copy.deepcopy(policies or {})

    def app(self, sid):
        return self.live._check(sid).app if sid else "main"

    def rules(self, sid):
        result = []
        if self.policies:
            result.append(self.policies[self.app(sid)])
        if sid and self.service.task:
            for entry in self.service.task.scope.values():
                if entry["session"] == sid and ("read_fields" in entry or "edit_fields" in entry):
                    result.append(entry)
        return result

    def windows(self, sid):
        inv = self.live.windows(sid)
        return stripped(inv) if self.rules(sid) else inv

    def opened(self, **args):
        if self.policies and self.backend.platform == "windows":
            args["_complete"] = True
        snap = self.live.open(**args)
        sid = snap["session"]
        try:
            return project(snap, self.rules(sid))
        except Exception:
            self.live.close(sid)
            raise

    def observe(self, **args):
        sid = args.get("session")
        rules = self.rules(sid)
        if not rules:
            return self.live.observe(**args) if sid else self.backend.observe(**args)
        if args.get("visual") or args.get("offset") or args.get("view") in ("preview", "vision"):
            raise Refused("visual or paged access is not available with field limits")
        ref = args.get("ref", args.get("key"))
        if not sid and (args["view"] == "read") != (ref is not None):
            raise Refused("a field read needs its key")
        if sid and ref is not None and args.get("offset") is not None:
            raise Refused("no paging a field read")
        snap = self.scan(sid)
        if ref is None:
            return snap
        permitted = [normal(c) for c in snap["controls"]]
        if not any(r["ref"] == ref and "read" in r["actions"] and r["enabled"] for r in permitted):
            raise Refused("field not available for reading")
        value = self.live.observe(**args) if sid else self.backend.observe(**args)
        if identity(value, sid, read=True) != identity(snap, sid, read=True):
            raise Refused("field binding changed")
        payload = "text" if sid else "value"
        if not isinstance(value.get(payload), str):
            raise Refused("field contents unavailable")
        return {**stripped(value), payload: value[payload]}

    def _snapshot(self, sid):
        if not sid:
            return self.backend.observe("scan")
        if self.backend.platform == "windows":
            return self.live.observe(sid, _complete=True)
        return self.live.observe(sid)

    def scan(self, sid):
        return project(self._snapshot(sid), self.rules(sid))

    def review_view(self, sid):
        """Never read ungranted values, even to construct a confirmation digest."""
        snap = self._snapshot(sid)
        view = project(snap, self.rules(sid))
        allowed = [normal(c) for c in view["controls"]]
        readable = {r["ref"] for r in allowed if "read" in r["actions"]}
        all_rows = [normal(c) for c in snap["controls"]]
        for row in all_rows:
            if not row["visible"]:
                continue
            actions = row["actions"]
            if ("set" in actions or "read" in actions) and row["ref"] not in readable:
                raise Refused("owner review cannot bind all visible values within field limits")
        # The unprojected structure stays in memory. A change to a hidden label
        # or window title invalidates review without exposing it to the caller.
        return view, (snap.get("title"), snap.get("windows"), all_rows)

    def restrict(self, job):
        sid = job.get("session")
        if not self.rules(sid):
            return None
        if job["op"] not in ("click", "toggle", "select", "set") or (
            ("target" in job) == ("ref" in job)
        ):
            raise Refused("field limits require a named semantic operation")
        snap = self.scan(sid)
        if sid and job.get("window_ref", snap["window_ref"]) != snap["window_ref"]:
            raise Refused("window changed")
        label = job.get("target", "")
        key, wanted = (
            ("ref", job["ref"])
            if "ref" in job
            else (
                ("automation_id", label[1:])
                if self.backend.platform == "windows" and label.startswith("#")
                else ("name", label)
            )
        )
        hits = [normal(c) for c in snap["controls"] if normal(c).get(key) == wanted]
        if len(hits) != 1 or not hits[0]["enabled"] or job["op"] not in hits[0]["actions"]:
            raise Refused("action outside field permissions")
        row = hits[0]
        if sid:
            job.pop("target", None)
            job.update(ref=row["ref"], window_ref=snap["window_ref"])
        return row, identity(snap, sid)


def identity(snap, sid, *, read=False):
    if not sid:
        keys = ("binding",)
    elif read:
        keys = ("session", "window_ref")
    else:
        keys = ("session", "window_ref", "pid", "app") + (
            ("server_pid", "display") if "display" in snap else ("desktop", "binding")
        )
    if any(not snap.get(k) for k in keys) or (sid and snap["session"] != sid):
        raise Refused("cannot prove window binding; refresh or rebuild the adapter")
    return tuple(snap[k] for k in keys)
