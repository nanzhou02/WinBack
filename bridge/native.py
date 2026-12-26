"""Strict platform adapters. Only the service owner configures paths and launch targets."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from linux.winback import runner

ROOT = Path(__file__).resolve().parents[1]
WEIXIN_ROUTE = "weixin-button"
WEIXIN_PROVIDER = "Weixin.WM_LBUTTONDOWN+WM_LBUTTONUP"
WEIXIN_NEXT = {"login": "proxy", "proxy": "login"}
WEIXIN_BUTTONS = {
    "login": ("Network proxy settings", "网络代理设置"),
    "proxy": ("Back", "返回"),
}


def weixin_button(raw, page):
    return (
        isinstance(raw, dict)
        and isinstance(page, str)
        and raw.get("weixinPage") == page
        and raw.get("name") in WEIXIN_BUTTONS.get(page, ())
        and raw.get("type") == "Button"
        and raw.get("enabled") is True
        and raw.get("offscreen") is False
        and raw.get("actions") == ["invoke"]
        and not raw.get("nativeEdit")
    )


class Refused(Exception):
    def __init__(self, reason, *, uncertain=False):
        self.reason = reason
        self.uncertain = uncertain
        super().__init__(reason)


class InspectionInterrupted(Refused):
    """Discard this incomplete read. A new observation may have different refs."""


def aliases(items):
    approved = {}
    for item in items:
        name, _, binary = item.partition("=")
        if (
            not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", name)
            or name in runner.APPS.values()
            or name in approved
            or not Path(binary).is_absolute()
        ):
            raise ValueError("expected a unique application alias NAME=/absolute/path")
        path = Path(binary).resolve(strict=True)
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError("application executable not available")
        approved[name] = path
    return approved


class Linux:
    platform = "linux"

    def __init__(
        self,
        root,
        extra=None,
        *,
        grants=None,
        visual=(),
        shortcuts=(),
        exports=(),
        limit=4,
        agents=(),
    ):
        from .generic import Applications

        self.root = Path(root).resolve()
        self.extra = extra or {}
        self.apps = sorted([*runner.APPS.values(), *self.extra])
        if set(self.extra).intersection(grants or {}):
            raise ValueError("diagnostic and interactive aliases must be distinct")
        self.live = Applications(self.root, grants or {}, visual, shortcuts, exports, limit)
        self.agents = set(agents)
        if not self.agents.issubset(self.live.grants):
            raise ValueError("--agent-app needs a matching --allow-app registration")

    def status(self):
        deps = ("Xvfb", "xvfb-run", "dbus-run-session", "xauth", "xfwm4", "tesseract", "gsettings")
        try:
            # Check the same interpreter the private worker will actually use.
            python_ready = (
                subprocess.run(
                    [
                        "/usr/bin/python3",
                        "-Bs",
                        "-c",
                        "import gi, Xlib, PIL.Image; gi.require_version('Atspi','2.0'); from gi.repository import Atspi",
                    ],
                    env={
                        k: os.environ[k]
                        for k in ("PATH", "GI_TYPELIB_PATH", "PYTHONPATH", "LD_LIBRARY_PATH")
                        if k in os.environ
                    },
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=6,
                ).returncode
                == 0
            )
        except (OSError, subprocess.TimeoutExpired):
            python_ready = False
        return dict(
            worker_imports_ready=python_ready,
            interactive=self.live.status(),
            agent_apps=sorted(self.agents),
            apps={
                app: dict(
                    installed=bool(shutil.which(str(self.extra.get(app, app)))),
                    jobs=[op for op, prog in runner.APPS.items() if prog == app],
                )
                for app in self.apps
            },
            launchers={name: bool(shutil.which(name)) for name in deps},
            scope="new private Xvfb workers only; never attaches to a user desktop",
        )

    def _worker(self, job):
        readonly = job["op"] == "probe"
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix="probe-" if readonly else "run-", dir=self.root))
        try:
            # The MCP SDK venv is independent of the distro interpreter with GTK and AT-SPI.
            result = runner.run(directory, job, python="/usr/bin/python3")
            if (
                result.get("strict_background") is not True
                or result.get("foreground_fallback") is not False
                or not result.get("server_pid")
                or not result.get("display")
            ):
                raise Refused("missing isolation evidence", uncertain=not readonly)
            result["output"] = str(directory)
            (directory / "report.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n"
            )
            return result
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            raise Refused(
                f"private worker stopped ({type(exc).__name__}); inspect {directory}",
                uncertain=not readonly,
            ) from exc

    def probe(self, app, label=None):
        req = runner.probe_request(app, label, self.extra)
        if not shutil.which(str(self.extra.get(app, app))):
            raise Refused("application not installed")
        return self._worker(req)

    def prepare(self, job):
        if self.live.grants and "session" in job:
            return self.live.prepare(job)
        job = runner.validate(job.copy())
        app = runner.APPS[job["op"]]
        probe = self.probe(app)
        route = probe["recommendation"]["route"]
        permitted = {
            "write": ("AT-SPI",),
            "multiply": ("AT-SPI",),
            "folder": ("OCR + XTEST", "AT-SPI"),
            "rectangle": ("XTEST",),
        }
        if route not in permitted[job["op"]]:
            raise Refused("no approved method: " + probe["recommendation"]["reason"])
        # Each plan is for the indicated recipe, never for coordinates on a previous frame.
        return dict(
            app=app,
            op=job["op"],
            route=route,
            private_key_or_pointer_input=job["op"] in ("folder", "rectangle"),
            probe=probe,
            scope="fresh private instance; re-probe actual target before action",
        ), (job, route)

    def execute(self, payload):
        from .generic import Bound

        if isinstance(payload, Bound):
            return self.live.execute(payload)
        job, route = payload
        result = self._worker(dict(runner.validate(job), expected_route=route))
        if not result.get("steps") or result["steps"][0].get("route") != route:
            raise Refused("inconsistent execution evidence", uncertain=True)
        return dict(result=result, verified=True, submitted=True)


class Windows:
    platform = "windows"
    exe = ROOT / "windows" / "bin" / "WinBack.exe"

    def __init__(
        self,
        root=None,
        *,
        grants=None,
        visual=(),
        shortcuts=(),
        exports=(),
        limit=4,
        agents=(),
        commands=None,
    ):
        from .windows_live import Panels

        self.agents = set(agents)
        self.live = Panels(
            self,
            root or Path.home() / "WinBack" / "runs",
            grants or {},
            visual,
            shortcuts,
            exports,
            limit,
            commands or {},
        )
        if not self.agents.issubset(self.live.grants):
            raise ValueError("--agent-app needs a matching --allow-app registration")

    def status(self):
        if self.live.grants:
            return dict(
                installed=self.exe.is_file(),
                scope="locally approved panel slots only; no foreground input",
                interactive=self.live.status(),
                agent_apps=sorted(self.agents),
            )
        return dict(installed=self.exe.is_file(), scope="locally authorized panel target only")

    def _native(self, *args):
        scoped = args[:1] == ("--slot",) and args[2:3] == ("scope",)
        writing = args[0] == "run" or scoped and args[5:6] == ("run",)
        if not self.exe.is_file():
            raise Refused("build the Windows adapter with windows/Start.cmd and authorize a window")
        try:
            options = dict(stdin=subprocess.DEVNULL)
            if scoped and writing and args[6:7] == ("set",):
                # Avoid exposing document contents in the Windows process list.
                options = dict(input=args[-1].encode("utf-8"))
                args = (*args[:-1], "--stdin-value")
            elif args[:2] == ("run", "set") and len(args) == 5:
                # Older adapters reject this verb instead of typing a literal
                # placeholder into the target edit control.
                options = dict(input=args[-1].encode("utf-8"))
                args = ("run-stdin", *args[1:-1])
            p = subprocess.run(
                [str(self.exe), *args],
                cwd=self.exe.parent,
                **options,
                capture_output=True,
                timeout=38,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            reply = json.loads(p.stdout.decode("utf-8-sig"))
            if not isinstance(reply, dict):
                raise ValueError("invalid Windows response")
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            raise Refused("Windows adapter failed or timed out", uncertain=writing) from exc
        if p.returncode or reply.get("ok") is not True:
            raise Refused(
                str(reply.get("error", "Windows refused this operation"))[:400],
                uncertain=bool(reply.get("maybeSubmitted", writing)),
            )
        return reply

    def probe(self, label=None, app=None):
        if self.live.grants:
            return self.live.probe(app, label)
        data = self._native("probe")
        if data.get("strictBackground") is not True or data.get("session") not in ("main", "child"):
            raise Refused("rebuild the strict Windows adapter before use")
        if label is not None:
            data["match"] = self._native("auto", "find", label)
        return data

    def observe(self, view, key=None):
        self.probe()
        if view == "read" and key:
            return self._native("read", key)
        if view in ("scan", "vision", "preview") and key is None:
            return self._native(view)
        raise Refused("invalid observation")

    @staticmethod
    def _check(probe, route, session):
        if not probe.get("canAct") or not probe.get("foreground", {}).get("allowed"):
            raise Refused("panel grant or focus policy does not permit an action")
        if session != probe["session"]:
            raise Refused("session changed")
        if route in ("child-ocr", "child-image", "child-drag"):
            if session != "child" or not probe.get("canClick"):
                raise Refused("coordinate input needs a separately authorized child session")
        elif route == WEIXIN_ROUTE:
            if session != "main":
                raise Refused("unexpected Weixin desktop")
        elif route not in ("uia", "ocr-uia") and not (
            route == "win32-edit" and probe.get("version") == 1
        ):
            raise Refused("unapproved action method")

    @staticmethod
    def _provider(plan, action):
        # An older WinBack.exe can report the same 'uia' route and still
        # activate the target with InvokePattern. Reject it before dispatch.
        provider = plan.get("provider")
        control = plan.get("control") or {}
        if plan["route"] == WEIXIN_ROUTE:
            if (
                plan["session"] != "main"
                or action != "click"
                or plan.get("operation") != action
                or plan.get("app") != "Weixin"
                or provider != WEIXIN_PROVIDER
                or not isinstance(control, dict)
                or not weixin_button(control, control.get("weixinPage"))
            ):
                raise Refused("invalid Weixin navigation plan")
            return provider
        if isinstance(control, dict) and control.get("weixinPage") is not None:
            raise Refused("unexpected fallback for Weixin navigation")
        if plan["session"] == "main":
            expected = {
                "set": "LegacyIAccessible.SetValue",
                "click": "LegacyIAccessible.DoDefaultAction",
                "toggle": "LegacyIAccessible.DoDefaultAction",
                "select": "LegacyIAccessible.Select",
            }.get(action)
            if plan["route"] == "win32-edit":
                expected = "EM_REPLACESEL" if action == "set" else None
            if not expected or provider != expected:
                raise Refused("missing background provider; rebuild with windows/Start.cmd")
        return provider

    def prepare(self, job):
        if self.live.grants:
            return self.live.prepare(job)
        info = self.probe()
        op, target = job["op"], job["target"]
        if op not in ("click", "set", "select", "toggle", "point") or ("text" in job) != (
            op == "set"
        ):
            raise Refused("invalid Windows operation or text")
        if op == "set" and len(job["text"].encode("utf-16-le")) > 2048:
            raise Refused("field too long")
        plan = self._native("auto", op, target)
        self._check(info, plan.get("route"), plan.get("session"))
        provider = self._provider(plan, op)
        page = None
        if plan["route"] == WEIXIN_ROUTE:
            if plan.get("target") != target:
                raise Refused("wrong Weixin target")
            page = WEIXIN_NEXT[plan["control"]["weixinPage"]]
        ticket = plan.pop("ticket", None)
        if not ticket:
            raise Refused("no native action ticket")
        args = ["run", op, target, ticket]
        if op == "set":
            args.append(job["text"])
        return plan, (args, plan["route"], plan["session"], provider, page)

    def execute(self, payload):
        if self.live.grants:
            return self.live.execute(payload)
        args, route, session, provider, page = payload
        self._check(self.probe(), route, session)
        result = self._native(*args)
        if (
            result.get("submitted") is not True
            or result.get("session") != session
            or result.get("route") != route
            or result.get("provider") != provider
            or (page and (result.get("verified") is not True or result.get("page") != page))
        ):
            raise Refused("ambiguous Windows response", uncertain=True)
        return dict(
            result=result,
            submitted=True,
            verified=page is not None,
            next="Use winback_observe to check the intended effect. Do not replay.",
        )
