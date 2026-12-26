"""One-shot postconditions for semantic, same-window MCP actions."""

import copy
import time
from types import SimpleNamespace

from . import verification as proof
from .access import identity, normal
from .native import Refused

# IDs such as c3 belong to a particular planner observation. Never use them
# across manual execution. Explicit OCR would also require a separate grant.
EXPECT = copy.deepcopy(proof.CONDITION)
del EXPECT["properties"]["field"]
EXPECT["properties"]["source"]["enum"].remove("ocr")
TIMEOUT = dict(type="integer", minimum=100, maximum=15000)


def require(ok):
    if not ok:
        raise Refused("cannot verify an incomplete, changed or ambiguous target")


class Effect:
    def __init__(self, access, job, spec, timeout):
        self.access = access
        self.sid = job.get("session")
        if job["op"] not in ("click", "select", "toggle", "set", "type") or (
            not self.sid and (access.backend.platform != "windows" or access.live.grants)
        ):
            raise Refused("expect requires one semantic operation on a live window")
        self.spec = spec
        self.timeout = timeout / 1000
        self.window = job.get("window_ref")
        proof.validate(spec, {"app": {"read": True}}, "app")
        self.binding = None
        self.already, self.before = self.inspect()

    def inspect(self):
        spec = self.spec
        source = spec["source"]
        snap = self.access.scan(self.sid)
        binding = identity(snap, self.sid)
        if self.binding is None:
            self.binding = binding
        require(
            self.binding == binding and (not self.window or self.window == snap.get("window_ref"))
        )
        require(
            not snap.get("partial") and not snap.get("skipped") and snap.get("next_offset") is None
        )
        require(
            not snap.get("field_limited")
            or (source != "window" and spec.get("present") is not False)
        )
        if self.sid:
            windows = snap["windows"]
            require([w["window_ref"] for w in windows if w["active"]] == [snap["window_ref"]])
        else:
            windows = [dict(title=snap["title"], active=True)]
        items = []
        if source == "window":
            baseline = next(w["title"] for w in windows if w["active"])
            require(not baseline.endswith("…"))
        else:
            require(snap.get("semantic", snap.get("atspi", not self.sid)))
            items = [normal(c) for c in snap["controls"]]
            items = [
                dict(r, id=str(i), disabled=not r["enabled"])
                for i, r in enumerate(items)
                if r.get("visible", True)
            ]
        view = SimpleNamespace(
            display=dict(items=items, windows=windows, next=None),
            values={},
            offset=0,
            snapshot=dict(semantic=True),
        )
        if source != "window":
            matches = (
                [r for r in items if r.get("multiline")]
                if source == "document"
                else proof.matches(view, spec)
            )
            require(len(matches) <= 1)
            row = matches[0] if matches else None
            if source == "control":
                key = proof.operator(spec)
                require(
                    key == "present" or (row and (key == "enabled" or type(row.get(key)) is bool))
                )
                baseline = bool(row) if key == "present" else row[key]
            else:
                require(row and row["enabled"] and "read" in row["actions"])
                data = (
                    self.access.observe(session=self.sid, ref=row["ref"])
                    if self.sid
                    else self.access.observe(view="read", key=row["ref"])
                )
                require(identity(data, self.sid, read=True) == identity(snap, self.sid, read=True))
                baseline = data["text" if self.sid else "value"]
                require(isinstance(baseline, str))
                view.values[row["id"]] = baseline
        return proof.evaluate(spec, view, {}), baseline

    def recheck(self):
        already, now = self.inspect()
        require(not already and now == self.before)

    def verify(self, result):
        """The single dispatch has completed. This loop may only read."""
        end = time.monotonic() + self.timeout
        try:
            while True:
                passed, _ = self.inspect()
                left = end - time.monotonic()
                if passed and left >= 0:
                    result.update(
                        verified=True,
                        outcome="verified",
                        maybe_submitted=False,
                        verification=dict(
                            source=self.spec["source"], test=proof.operator(self.spec), passed=True
                        ),
                        next="Confirmed by a fresh read of the same window.",
                    )
                    return result
                if left <= 0:
                    break
                time.sleep(min(0.10, left))
        except Exception as exc:
            raise Refused(
                "lost verification after submission; inspect without replay", uncertain=True
            ) from exc
        raise Refused(
            "expected effect not observed after submission; inspect without replay", uncertain=True
        )
