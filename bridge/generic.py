"""Local grants, lifetime and ticket binding for interactive Linux apps."""

import contextlib
import secrets
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .native import InspectionInterrupted, Refused


@dataclass(frozen=True)
class Bound:
    session: str
    nonce: str
    route: str


@dataclass
class Instance:
    app: str
    worker: object
    directory: Path
    startup_ref: str | None = None

    def close(self):
        try:
            self.worker.close()
        finally:
            with contextlib.suppress(OSError):
                self.directory.rmdir()  # Only remove our empty working directory.


class Applications:
    """Each new session has its own supervised application, X server and bus."""

    def __init__(self, root, grants, visual, shortcuts=(), exports=(), limit=4):
        self.root = Path(root)
        self.grants = dict(grants)
        self.visual, self.shortcuts, self.exports = set(visual), set(shortcuts), set(exports)
        for name, allowed in (
            ("visual", self.visual),
            ("shortcut", self.shortcuts),
            ("export", self.exports),
        ):
            if not allowed.issubset(self.grants):
                raise ValueError(f"--{name}-app needs a matching --allow-app registration")
        if type(limit) is not int or not 1 <= limit <= 6:
            raise ValueError("expected 1 to 6 private sessions")
        self.limit = limit
        self.instances = {}

    def _reap(self):
        for sid, instance in list(self.instances.items()):
            if not instance.worker.alive():
                self.instances.pop(sid).close()

    def status(self):
        self._reap()
        last = next(reversed(self.instances), None)
        return dict(
            allowed={
                name: dict(
                    visual=name in self.visual,
                    shortcuts=name in self.shortcuts,
                    export=name in self.exports,
                )
                for name in self.grants
            },
            active=self.instances[last].app if last else None,
            session=last,
            sessions=[dict(app=item.app, session=sid) for sid, item in self.instances.items()],
            max_sessions=self.limit,
            idle_seconds=300,
        )

    def _check(self, session):
        self._reap()
        if session not in self.instances:
            raise Refused(
                "no matching live session; inspect status before opening another instance"
            )
        return self.instances[session]

    def open(self, app, alongside=False):
        from .live_worker import Worker, WorkerError

        self._reap()
        if (
            (self.instances and not alongside)
            or len(self.instances) >= self.limit
            or app not in self.grants
        ):
            raise Refused("not authorized, missing alongside:true or reached private session limit")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix="live-", dir=self.root))
        sid = secrets.token_hex(16)
        try:
            self.instances[sid] = Instance(app, Worker(self.grants[app], directory), directory)
            initial = self.observe(sid)
            if len(initial.get("windows", [])) == 1:
                self.instances[sid].startup_ref = initial["window_ref"]
            return initial
        except Exception as exc:
            if sid in self.instances:
                self.instances.pop(sid).close()
            else:
                with contextlib.suppress(OSError):
                    directory.rmdir()
            if isinstance(exc, WorkerError):
                raise Refused(str(exc)) from exc
            raise

    def close(self, session=None):
        if session is not None:
            self._check(session)
        for sid in [session] if session is not None else list(self.instances):
            self.instances.pop(sid).close()
        return {"closed": True}

    def _call(self, session, command, **params):
        from .live_worker import WorkerError

        instance = self._check(session)
        app = instance.app
        if app in self.shortcuts:
            params["shortcuts"] = True
        if app in self.exports:
            params["export"] = True
        try:
            data = instance.worker.call(
                dict(command=command, visual_allowed=app in self.visual, **params)
            )
        except WorkerError as exc:
            if command == "read" and exc.inspection_interrupted and not exc.uncertain:
                raise InspectionInterrupted(str(exc)) from exc
            raise Refused(str(exc), uncertain=exc.uncertain) from exc
        if (
            data.get("strict_background") is not True
            or data.get("foreground_fallback") is not False
            or not all(data.get(k) for k in ("display", "server_pid", "pid"))
        ):
            self.instances.pop(session).close()
            raise Refused("missing isolation evidence", uncertain=command == "execute")
        return dict(data, app=app, session=session)

    def windows(self, session):
        return self._call(session, "windows")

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
