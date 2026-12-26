"""Small per-connection action broker. No shell, transport or platform flags in tool input."""

import copy
import secrets
import threading
import time

from jsonschema import Draft202012Validator

from .native import Refused


def obj(properties=None, required=()):
    return {
        "type": "object",
        "properties": properties or {},
        "required": list(required),
        "additionalProperties": False,
    }


def string(limit):
    return {"type": "string", "minLength": 1, "maxLength": limit, "pattern": r"^[^\x00-\x1f\x7f]+$"}


def tools(backend):
    linux = backend.platform == "linux"
    ticket = obj({"ticket": {"type": "string", "pattern": "^[A-Za-z0-9_-]{32}$"}}, ["ticket"])
    fields = {"label": string(160)}
    if linux:
        fields["app"] = {"type": "string", "enum": backend.apps}
        number = {"type": "integer", "minimum": 1, "maximum": 99}
        plan = obj(
            {
                "op": {"type": "string", "enum": ["write", "multiply", "folder", "rectangle"]},
                "text": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 20000,
                    "description": "For write. Non-sensitive UTF-8, LF line endings.",
                },
                "a": number,
                "b": number,
                "name": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,35}$"},
                "end": {
                    "type": "array",
                    "minItems": 2,
                    "maxItems": 2,
                    "items": {"type": "number"},
                    "description": "For rectangle, [x,y] in [0.46..0.64,0.50..0.69].",
                },
            },
            ["op"],
        )
        plan_doc = (
            "Probe in a disposable display, then plan ONE Linux recipe. Exactly: write + text (Mousepad), "
            "multiply + a,b (MATE), folder + name (Thunar), rectangle + end (Inkscape). "
            "Execution reopens a new private instance and checks the live controls."
        )
    else:
        plan = obj(
            {
                "op": {"type": "string", "enum": ["set", "click", "toggle", "select", "point"]},
                "target": dict(
                    string(160),
                    description="Exact label, #AutomationId, or x,y@frame for an authorized child point.",
                ),
                "text": {"type": "string", "maxLength": 1024, "pattern": r"^[^\x00-\x1f\x7f]*$"},
            },
            ["op", "target"],
        )
        plan_doc = (
            "Plan one permitted Windows panel action. Only set takes text. "
            "Never send secrets. A point requires the authorized child session and preview frame."
        )
    specs = {
        "winback_status": (
            "Show this host's policy, supported jobs and local dependencies without touching any window.",
            obj(),
        ),
        "winback_probe": (
            "Inspect a new private application instance on Linux or the locally authorized window on Windows. "
            "Optional exact label. Returns actual capabilities and constraints. No clicks or typing.",
            obj(fields, ["app"] if linux else []),
        ),
        "winback_plan": (plan_doc + " Replaces any pending plan. No target action yet.", plan),
        "winback_execute": (
            "Consume a reviewed ticket once, within 60 seconds. Never retry after an uncertain outcome. "
            "On Windows verify the effect separately.",
            ticket,
        ),
        "winback_cancel": (
            "Discard a pending ticket. Does not undo or interrupt a submitted action.",
            ticket,
        ),
    }
    if not linux:
        specs["winback_observe"] = (
            "Read authorized Windows controls or one value (read requires key). "
            "vision performs local OCR; preview saves a local PNG. Use only with permission.",
            obj(
                {
                    "view": {"type": "string", "enum": ["scan", "read", "vision", "preview"]},
                    "key": {"type": "string", "pattern": "^[a-f0-9]{20}$"},
                },
                ["view"],
            ),
        )
    return specs


class Service:
    """One outstanding intent. All execution parameters stay inside this server process."""

    def __init__(self, backend, clock=time.monotonic):
        self.backend = backend
        self.clock = clock
        self.specs = tools(backend)
        self.validators = {
            name: Draft202012Validator(schema) for name, (_, schema) in self.specs.items()
        }
        self.pending = None
        self.lock = threading.Lock()

    def call(self, name, arguments):
        if not self.lock.acquire(blocking=False):
            raise Refused("another operation is in progress")
        try:
            if self.pending and self.clock() >= self.pending[0]:
                self.pending = None
            if name not in self.specs or not self.validators[name].is_valid(arguments):
                raise Refused(
                    "unknown tool or invalid parameters; foreground overrides are forbidden"
                )
            result = self._dispatch(name, copy.deepcopy(arguments))
            return dict(**result, policy="strict_background", foreground_fallback=False)
        finally:
            self.lock.release()

    def _dispatch(self, name, args):
        if name == "winback_status":
            return dict(platform=self.backend.platform, **self.backend.status())
        if name == "winback_probe":
            return {"probe": self.backend.probe(**args)}
        if name == "winback_observe":
            return {"observation": self.backend.observe(**args)}
        if name == "winback_plan":
            self.pending = None
            plan, payload = self.backend.prepare(args)
            token = secrets.token_urlsafe(24)
            self.pending = (self.clock() + 60, token, payload)
            return dict(plan=plan, ticket=token, expires_in_seconds=60, submitted=False)
        if not self.pending or not secrets.compare_digest(self.pending[1], args["ticket"]):
            raise Refused("ticket missing, expired, cancelled, or already spent")
        _, _, payload = self.pending
        self.pending = None
        if name == "winback_cancel":
            return dict(cancelled=True, submitted=False)
        if name != "winback_execute":
            raise Refused("unsupported action")
        return self.backend.execute(payload)
