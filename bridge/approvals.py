"""Require a separate owner decision for a high-impact, exact, one-shot action."""

import hashlib
import json
import os
import re
import secrets
import time
import unicodedata

from winback_confirm import create, private

from .access import identity, normal
from .native import Refused

# Additional per-application labels are configured outside MCP. Text
# classification is a conservative guard, not an account or sandbox boundary.
_IMPACT = re.compile(
    r"发送|发出|转发|发帖|提交|下单|付款|支付|转账|购买|删除|清空|移除|覆盖|替换原|发布|上传|共享|授权|批准|汇款|确认订单|永久移除|撤销订单|退款|结账|结算|捐赠|分享|销毁|"
    r"\b(?:send|sendmail|sendmessage|submit|approve|authorize|pay|paynow|payment|transfer|buy|purchase|"
    r"checkout|place order|delete|remove|erase|wipe|trash|overwrite|replace existing|publish|post|"
    r"upload|share|forward|refund|donate|empty trash|discard changes)\b",
    re.I,
)


def critical(job, plan, labels=(), strict=False):
    if job["op"] not in ("click", "command", "toggle", "select", "point", "drag"):
        return False
    if strict:
        return True
    control = plan.get("control") or {}
    for word in (
        job.get("target"),
        plan.get("target"),
        control.get("name"),
        control.get("automation_id"),
        control.get("id"),
    ):
        if not word:
            continue
        if word in labels:
            return True
        value = unicodedata.normalize("NFKC", word)
        value = "".join(c for c in value if unicodedata.category(c) != "Cf")
        value = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", value)
        value = re.sub(r"[_&.\-]+", " ", value)
        value = re.sub(r"(?<=[a-zA-Z])(?=\d)|(?<=\d)(?=[a-zA-Z])", " ", value)
        if _IMPACT.search(value) or _IMPACT.search(re.sub(r"\s+", "", value)):
            return True
    return False


def context(access, sid):
    """Keep an in-memory commitment only. No field contents or titles on disk."""
    snap, structure = access.review_view(sid)
    if (
        snap.get("partial")
        or snap.get("skipped")
        or snap.get("next_offset") is not None
        or not snap.get("semantic", snap.get("atspi", not sid))
    ):
        raise Refused("manual review needs one complete semantic view")
    fields = []
    rows = [normal(c) for c in snap["controls"]]
    for row in rows:
        if not row["visible"]:
            continue
        if "read" not in row["actions"]:
            continue
        if len(fields) >= 12 or not row["enabled"]:
            raise Refused("cannot bind all authorized fields")
        read = (
            access.observe(session=sid, ref=row["ref"])
            if sid
            else access.observe(view="read", key=row["ref"])
        )
        if identity(read, sid, read=True) != identity(snap, sid, read=True):
            raise Refused("changed field during owner confirmation")
        fields.append(read["text" if sid else "value"])
    content = [identity(snap, sid), structure, fields]
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).digest(), len(fields)


class Approval:
    def __init__(self, directory, access, job, plan):
        if not directory:
            raise Refused("sensitive action blocked: a private local approval channel is required")
        self.directory = private(directory)
        self.sid = job.get("session")
        self.access = access
        self.binding, n = context(access, self.sid)
        request_id = secrets.token_hex(16)
        control = plan.get("control") or {}
        label = control.get("name") or job.get("target")
        if (
            not label
            or plan.get("route") not in ("AT-SPI", "uia")
            or job["op"] not in ("click", "toggle", "select")
        ):
            raise Refused("owner approval needs an identified semantic control")
        # Remove bidirectional overrides and terminal control characters.
        if len(label) >= 160 or label.endswith("…"):
            raise Refused("cannot review an incomplete target label")
        label = "".join(c for c in label if not unicodedata.category(c).startswith("C"))
        if not label.strip():
            raise Refused("cannot review an unidentified target")
        self.data = dict(
            id=request_id,
            app=access.app(self.sid),
            op=job["op"],
            target=label,
            fields=n,
            expires=time.time() + 60,
        )
        self.notice = self.directory / (request_id + ".request")
        self.reply = self.directory / (request_id + ".decision")
        create(self.notice, self.data)

    def status(self):
        state = "pending"
        if self.data["expires"] <= time.time():
            state = "expired"
        elif self.reply.exists():
            state = "denied"
            try:
                private(self.directory)
                if (
                    not self.reply.is_symlink()
                    and self.reply.is_file()
                    and self.reply.stat().st_size <= 8192
                    and (os.name != "posix" or self.reply.stat().st_uid == os.getuid())
                ):
                    row = json.loads(self.reply.read_bytes())
                    if (
                        isinstance(row, dict)
                        and row.get("request") == self.data
                        and row.get("approved") is True
                    ):
                        state = "approved"
            except (OSError, ValueError):
                pass
        return dict(state=state, id=self.data["id"])

    def verify(self):
        if self.status()["state"] != "approved":
            raise Refused("owner confirmation missing, denied or expired")
        if context(self.access, self.sid)[0] != self.binding:
            raise Refused("content changed after review; local confirmation invalid")

    def close(self):
        for path in (self.notice, self.reply):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass  # The matching in-memory ticket is already dead.
