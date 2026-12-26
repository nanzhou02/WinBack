"""The setup helper never trusts or replaces a different local registration."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import winback_connect as setup


class ConnectTests(unittest.TestCase):
    def setUp(self):
        self.args = SimpleNamespace(
            install=False,
            register=False,
            test_stdio=False,
            name="winback",
            target=None,
            policy_file=None,
            approval_dir=None,
            confirm_all=False,
            allow_app=[],
            agent_app=[],
            visual_app=[],
            shortcut_app=[],
            export_app=[],
            command_target=[],
        )
        self.status = dict(
            policy="strict_background",
            foreground_fallback=False,
            platform="linux",
            readiness={"state": "available_to_open"},
            protections=dict(field_limits=[]),
        )
        self.command = setup.command_for(self.args)
        self.registration = dict(
            name=self.args.name,
            enabled=True,
            transport=dict(command=self.command[0], args=self.command[1:]),
        )
        self.probe = Mock(return_value=SimpleNamespace(returncode=0))
        self.cli = patch.object(setup.shutil, "which", return_value="/opt/codex")
        self.cli.start()
        self.addCleanup(self.cli.stop)
        run = patch.object(setup.subprocess, "run", self.probe)
        run.start()
        self.addCleanup(run.stop)

    def test_default_checks_do_not_add_or_open_any_app(self):
        with patch.object(setup, "read_json", side_effect=[self.status, []]) as reads:
            self.assertEqual(setup.connect(self.args)["registration"], "missing")
            self.assertEqual(reads.call_count, 2)
            self.assertEqual(reads.call_args_list[0].args[0][-1], "--check")
            self.assertEqual(reads.call_args.args[0][1:], ["mcp", "list", "--json"])
            self.probe.assert_called_once()

    def test_register_once_then_verify(self):
        self.args.register = True
        responses = [self.status, self.status, [], self.registration]
        with patch.object(setup, "read_json", side_effect=responses) as reads:
            saved = setup.connect(self.args)
            self.assertEqual(saved["registration"], "added")
            self.assertIn("bridge.connection", reads.call_args_list[1].args[0])
            self.assertEqual(
                self.probe.call_args_list[-1].args[0][1:5], ["mcp", "add", "winback", "--"]
            )
            self.assertEqual(reads.call_args.args[0][1:], ["mcp", "get", "winback", "--json"])
        self.probe.reset_mock()
        with patch.object(
            setup, "read_json", side_effect=[self.status, self.status, [self.registration]]
        ):
            self.assertEqual(setup.connect(self.args)["registration"], "matching")
            self.probe.assert_called_once()

    def test_disabled_or_conflicting_entry_never_overwritten(self):
        self.args.register = True
        for entry in (
            self.registration | {"enabled": False},
            self.registration | {"transport": {}},
        ):
            with patch.object(setup, "read_json", side_effect=[self.status, self.status, [entry]]):
                with self.assertRaisesRegex(ValueError, "not overwritten"):
                    setup.connect(self.args)
                self.probe.assert_called_once()
                self.probe.reset_mock()

    def test_bad_server_or_missing_dependency_blocks_registration(self):
        self.args.register = True
        for reply in [self.status | dict(protections={}), ValueError("not ready")]:
            with (
                patch.object(setup, "read_json", side_effect=[self.status, reply]),
                self.assertRaises(ValueError),
            ):
                setup.connect(self.args)
            self.probe.assert_called_once()
            self.probe.reset_mock()
        self.probe.return_value.returncode = 1
        with self.assertRaisesRegex(ValueError, "install"):
            setup.connect(self.args)

    def test_cannot_overwrite_venv_or_follow_an_existing_link(self):
        self.args.install = True
        with tempfile.TemporaryDirectory() as tmp, patch.object(setup, "ROOT", Path(tmp)):
            (Path(tmp) / ".venv").mkdir()
            with self.assertRaisesRegex(ValueError, "refusing"):
                setup.command_for(self.args)
        self.probe.assert_not_called()


class LocalTransport(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith("linux"), "exercises the local Linux adapter")
    def test_new_server_without_application_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "owner.json"
            config.write_text('{"demo":{}}', encoding="utf-8")
            result = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "bridge.connection",
                    "--allow-app",
                    "demo=/bin/true",
                    "--agent-app",
                    "demo",
                    "--policy-file",
                    str(config),
                    "--output-root",
                    str(root / "runs"),
                ],
                cwd=setup.ROOT,
                check=True,
                capture_output=True,
                timeout=40,
            )
            handshake = json.loads(result.stdout)
            self.assertEqual(handshake["tools"], 12)
            self.assertEqual(handshake["protections"]["field_limits"], ["demo"])
            self.assertFalse((root / "runs").exists())
