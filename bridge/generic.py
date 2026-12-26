"""Local grants, lifetime and ticket binding for interactive Linux apps."""

import contextlib
import secrets
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .native import Refused


@dataclass(frozen=True)
class Bound:
    session: str
    nonce: str
    route: str


class Applications:
    """One newly launched app per MCP connection. No attach or public RPC."""

    def __init__(self, root, grants, visual):
        self.root = Path(root)
        self.grants = dict(grants)
        self.visual = set(visual)
        if not self.visual.issubset(self.grants):
            raise ValueError("--visual-app needs a matching --allow-app registration")
        self.worker = self.session = self.app = None
        self.directory = None

    def _reap(self):
        if self.worker and not self.worker.alive():
            self.close()

    def status(self):
        self._reap()
        return dict(
            allowed={name: {"visual": name in self.visual} for name in self.grants},
            active=self.app,
            session=self.session,
            idle_seconds=300,
        )

    def _check(self, session):
        self._reap()
        if not self.worker or self.session != session:
            raise Refused(
                "no matching live session; inspect status before opening another instance"
            )

    def open(self, app):
        from .live_worker import Worker, WorkerError

        self._reap()
        if self.worker or app not in self.grants:
            raise Refused("already open or not authorized by the local user")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory = Path(tempfile.mkdtemp(prefix="live-", dir=self.root))
        try:
            self.worker = Worker(self.grants[app], self.directory)
            self.app, self.session = app, secrets.token_hex(16)
            return self.observe(self.session)
        except WorkerError as exc:
            self.close()
            raise Refused(str(exc)) from exc
        except Exception:
            self.close()
            raise

    def close(self, session=None):
        if session is not None:
            self._check(session)
        worker = self.worker
        self.worker = self.app = self.session = None
        if worker:
            worker.close()
        if self.directory:
            with contextlib.suppress(OSError):
                self.directory.rmdir()  # Only remove our empty working directory.
            self.directory = None
        return {"closed": True}

    def _call(self, session, command, **params):
        from .live_worker import WorkerError

        self._check(session)
        try:
            data = self.worker.call(
                dict(command=command, visual_allowed=self.app in self.visual, **params)
            )
        except WorkerError as exc:
            raise Refused(str(exc), uncertain=exc.uncertain) from exc
        if (
            data.get("strict_background") is not True
            or data.get("foreground_fallback") is not False
            or not all(data.get(k) for k in ("display", "server_pid", "pid"))
        ):
            self.close()
            raise Refused("missing isolation evidence", uncertain=command == "execute")
        return dict(data, app=self.app, session=self.session)

    def observe(self, session, ref=None, visual=False, offset=0):
        if ref is not None:
            if visual or offset:
                raise Refused("a single control read cannot be combined with a scan")
            return self._call(session, "read", ref=ref)
        return self._call(session, "observe", visual=visual, offset=offset)

    def prepare(self, job):
        session = job.pop("session")
        plan = self._call(session, "plan", job=job)
        binding = Bound(session, plan.pop("_nonce"), plan["route"])
        return plan, binding

    def execute(self, binding):
        result = self._call(binding.session, "execute", nonce=binding.nonce)
        if result.get("submitted") is not True or result.get("route") != binding.route:
            raise Refused("uncertain operation; inspect without replay", uncertain=True)
        return dict(
            result=result,
            submitted=True,
            verified=result.get("verified") is True,
            next="Observe the current UI before the next step. Never replay an uncertain action.",
        )
