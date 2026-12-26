"""Review state that lives exactly as long as one pending MCP ticket."""

import copy

from .access import stripped
from .approvals import Approval, critical
from .effects import Effect
from .native import Refused


class Transaction:
    def __init__(self, service, job):
        self.service = service
        self.access = service.access
        self.approval = None
        self.effect = None
        spec = job.pop("expect", None)
        timeout = job.pop("timeout_ms", None)
        if timeout is not None and not spec:
            raise Refused("timeout_ms requires expect")
        if self.access.policies and not job.get("session") and self.access.live.grants:
            raise Refused("restricted service requires a registered session")
        self.restricted = self.access.restrict(job)
        self.job = copy.deepcopy(job)
        if spec is not None:
            self.effect = Effect(self.access, job, spec, timeout or 5000)

    def review(self, plan):
        sid = self.job.get("session")
        rules = self.access.rules(sid)
        if self.effect:
            if plan.get("route") not in ("AT-SPI", "uia", "win32-edit", "weixin-button", "XTEST"):
                raise Refused("manual effect checks require a semantic target")
            if not sid and self.effect.binding != (plan.get("binding"),):
                raise Refused("target changed after the initial effect check")
        if self.restricted:
            row, binding = self.restricted
            if (
                plan["route"] not in ("AT-SPI", "uia", "win32-edit", "weixin-button")
                or plan.get("action", self.job["op"]) not in row["actions"]
                or (not sid and (plan.get("binding"),) != binding)
                or (sid and self.job["window_ref"] != plan.get("window_ref"))
                or (not sid and (plan.get("control") or {}).get("key") != row["ref"])
            ):
                raise Refused("field grant no longer matches the proposed control")
        labels = [label for rule in rules for label in rule.get("confirm", [])]
        if critical(self.job, plan, labels, self.service.confirm_all):
            if self.service.task:
                raise Refused(
                    "sensitive action stopped before submission; use a single owner-reviewed plan"
                )
            self.approval = Approval(self.service.approval_dir, self.access, self.job, plan)
        if self.restricted:
            plan = stripped(plan)
            plan["control"] = row
        return plan

    def check(self):
        if self.approval:
            self.approval.verify()
        if self.restricted and self.access.restrict(self.job.copy()) != self.restricted:
            raise Refused("field identity or permissions changed")
        if self.effect:
            self.effect.recheck()

    def finish(self, response):
        if self.restricted:
            response["result"] = stripped(response["result"])
        if self.effect:
            return self.effect.verify(response)
        return response

    def close(self):
        if self.approval:
            self.approval.close()
