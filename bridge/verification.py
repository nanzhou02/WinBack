"""Bounded predicates over fresh, authorized observations and exact exported bytes.

The client fixes acceptance criteria before the first model turn. Decisions may
supply an additional wait condition, never change the goal checks. No expression
language, arbitrary source paths, regular expressions or access to other sessions.
"""

import csv
import hashlib
import io
import os
import re
import stat
from pathlib import Path

from .native import Refused


def text(limit=160, minimum=1):
    return {"type": "string", "minLength": minimum, "maxLength": limit}


def obj(fields, *required):
    return dict(
        type="object", properties=fields, required=list(required), additionalProperties=False
    )


APP = dict(type="string", pattern="^[a-z][a-z0-9-]{0,39}$")
SELECTOR = dict(
    name=text(160, 0),
    role=text(60),
    automation_id=text(160),
    field=dict(type="string", pattern="^c[0-9]{1,5}$"),
)
SOURCE = obj(dict(app=APP, **SELECTOR), "app")
CONDITION = obj(
    dict(
        source=dict(enum=["document", "field", "control", "window", "ocr"]),
        **SELECTOR,
        equals=text(10000, 0),
        contains=text(1000),
        enabled={"type": "boolean"},
        checked={"type": "boolean"},
        selected={"type": "boolean"},
        present={"type": "boolean"},
    ),
    "source",
)
CHECK = obj(
    dict(
        **{k: v for k, v in CONDITION["properties"].items() if k != "source"},
        app=APP,
        source=dict(enum=[*CONDITION["properties"]["source"]["enum"], "export"]),
        equals_field=SOURCE,
        contains_field=SOURCE,
        csv_rows=dict(type="integer", minimum=0, maximum=65536),
        csv_count=obj(
            dict(
                column=text(),
                value=text(512, 0),
                count=dict(type="integer", minimum=0, maximum=65536),
            ),
            "column",
            "value",
            "count",
        ),
    ),
    "app",
    "source",
)
OPS = set(CHECK["properties"]) - set(SELECTOR) - {"app", "source"}


def operator(spec):
    ops = OPS.intersection(spec)
    if len(ops) != 1:
        raise Refused("declare exactly one test per condition")
    return next(iter(ops))


def validate(spec, scope, app):
    op = operator(spec)
    source = spec["source"]
    policy = scope.get(app, {})
    keys = set(SELECTOR).intersection(spec)
    if app not in scope:
        raise Refused("unknown application in condition")
    if source in ("control", "field"):
        if not keys or (source == "control" and "field" in keys):
            raise Refused("a unique field or named control is required")
    elif keys:
        raise Refused("unexpected condition selector")
    if source in ("field", "document", "export") and not policy.get("read"):
        raise Refused("condition needs explicit read permission")
    if source == "export" and not policy.get("export"):
        raise Refused("no file grant for condition")
    if source == "ocr" and not policy.get("visual"):
        raise Refused("no visual grant for condition")
    if op in ("equals_field", "contains_field"):
        other = spec[op]
        if not scope.get(other["app"], {}).get("read") or not set(SELECTOR).intersection(other):
            raise Refused("comparison needs a scoped readable field")
    allowed = {
        "window": {"equals", "contains"},
        "control": {"present", "enabled", "checked", "selected"},
        "ocr": {"equals"},
        "field": {"equals", "contains", "equals_field", "contains_field"},
        "document": {
            "equals",
            "contains",
            "equals_field",
            "contains_field",
            "csv_rows",
            "csv_count",
        },
        "export": {"equals", "contains", "equals_field", "contains_field", "csv_rows", "csv_count"},
    }
    if op not in allowed[source]:
        raise Refused("invalid condition for this source")


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def matches(view, spec):
    return [
        item
        for item in view.display["items"]
        if all(
            item.get("id" if key == "field" else key) == spec[key]
            for key in SELECTOR
            if key in spec
        )
    ]


def readable(view, spec):
    rows = matches(view, spec)
    if len(rows) == 1:
        return view.values.get(rows[0]["id"])


def csv_matches(value, op, expected):
    try:
        rows = csv.reader(io.StringIO(value, newline=""), strict=True)
        header = next(rows)
        if not header or not all(header) or len(set(header)) != len(header):
            return False
        column = header.index(expected["column"]) if op == "csv_count" else None
        count = 0
        for row in rows:
            if len(row) != len(header):
                return False
            count += column is None or row[column] == expected["value"]
        return count == (expected["count"] if column is not None else expected)
    except (csv.Error, StopIteration, ValueError):
        return False


def evaluate(spec, view, views, exported=None):
    """A missing, ambiguous or unreadable source can never prove success."""
    source = spec["source"]
    op = operator(spec)
    expected = spec[op]
    if source == "control":
        rows = matches(view, spec)
        if op == "present":
            # The absence of a name on just one page is not proof of absence.
            return (
                len(rows) == 1
                if expected
                else (
                    view.snapshot["semantic"]
                    and not rows
                    and not view.offset
                    and view.display["next"] is None
                )
            )
        if len(rows) != 1:
            return False
        row = rows[0]
        actual = not row.get("disabled") if op == "enabled" else row.get(op)
        return actual is expected
    if source == "window":
        value = next(w["title"] for w in view.display["windows"] if w["active"])
    elif source == "ocr":
        return view.display.get("words", []).count(expected) == 1
    elif source == "document":
        value = document(view)
    elif source == "field":
        value = readable(view, spec)
    else:
        value = exported
    if value is None:
        return False
    if op in ("equals_field", "contains_field"):
        expected = readable(views[expected["app"]], expected)
        if not expected:
            return False
    if op in ("equals", "equals_field"):
        return value == expected
    if op in ("contains", "contains_field"):
        # A standalone numerical reading must match a whole signed token.
        if re.fullmatch(r"[+−-]?\d+(?:[.,]\d+)*", expected):
            return any(m.group() == expected for m in re.finditer(r"[+−-]?\d+(?:[.,]\d+)*", value))
        return expected in value
    return csv_matches(value, op, expected)


def document(view):
    rows = [i for i in view.display["items"] if i.get("multiline")]
    if len(rows) == 1 and not view.offset and view.display["next"] is None:
        return view.values.get(rows[0]["id"])


def artifact_text(artifact):
    """Re-read the server-created artifact, reject replacements or truncation."""
    path = Path(artifact["file"])
    try:
        original = path.lstat()
        if (
            not stat.S_ISREG(original.st_mode)
            or original.st_nlink != 1
            or original.st_size > 262144
        ):
            raise Refused("export is no longer a bounded regular file")
        fd = os.open(
            path,
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NONBLOCK", 0),
        )
        with os.fdopen(fd, "rb") as stream:
            if not os.path.samestat(original, os.fstat(stream.fileno())):
                raise Refused("export identity changed")
            data = stream.read(262145)
        if len(data) != artifact["bytes"] or hashlib.sha256(data).hexdigest() != artifact["sha256"]:
            raise Refused("export content changed")
        return data.decode("utf-8")
    except (ValueError, OSError) as exc:
        raise Refused("export missing or unreadable") from exc
