"""Window ownership, modal routing, private keys and exact document collection."""

import hashlib
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from winback import controls, windows
from winback.desktop import Stop


def row(parent=None, active=False, modal=False):
    return dict(
        active=active, parent=parent, modal=modal, dialog=bool(modal or parent), window=Mock()
    )


class Ownership(unittest.TestCase):
    def test_accept_nested_owned_modal(self):
        self.assertEqual(
            windows.check_tree({1: row(), 2: row(1, modal=True), 3: row(2, True, True)}), 3
        )

    def test_reject_missing_focus_parent_cycles_and_competing_modals(self):
        for records in (
            {},
            {1: row()},
            {1: row(active=True), 2: row(active=True)},
            {1: row(), 2: row(3, True, True)},
            {1: row(2), 2: row(1, True, True)},
            {1: row(active=True), 2: row(1, modal=True)},
            {1: row(), 2: row(active=True, modal=True)},
            {1: row(), 2: row(1, True, True), 3: row(1, modal=True)},
        ):
            with self.subTest(records=list(records)), self.assertRaises(Stop):
                windows.check_tree(records)

    def test_reject_background_switch_during_popup_and_wrong_refs(self):
        router = windows.Windows.__new__(windows.Windows)
        router.refs = {1: "one", 2: "two"}
        normal = {1: row(active=True), 2: row()}
        modal = {1: row(), 2: row(1, True, True)}
        router._refresh = Mock(return_value=({"active_ref": "one"}, normal, 1))
        job = dict(op="switch", destination="two")
        for ref in (None, "two", "absent"):
            with self.assertRaises(Stop):
                router.handle(dict(command="plan", job=dict(job, window_ref=ref)))
        for records, active, destination in (
            (normal, 1, "one"),
            (normal, 1, "other-session"),
            (modal, 2, "one"),
        ):
            with self.assertRaises(Stop):
                router._extra(dict(job, destination=destination), {}, records, active)
        normal[2]["title"] = "second"
        plan = router.handle(dict(command="plan", job=dict(job, window_ref="one")))
        self.assertFalse(plan["submitted"])
        self.assertEqual(plan["route"], "private window manager")
        with self.assertRaises(Stop):
            router.handle(dict(command="execute", nonce="wrong"))
        with self.assertRaises(Stop):
            router.handle(dict(command="execute", nonce=plan["_nonce"]))

    def test_shortcut_whitelist(self):
        router = windows.Windows.__new__(windows.Windows)
        router.current = Mock()
        normal = {1: row(active=True)}
        modal = {1: row(), 2: row(1, True, True)}
        allowed = {"shortcuts": True}
        for rights, command, records, wid in (
            ({}, "find", normal, 1),
            (allowed, "cancel", normal, 1),
            (allowed, "new_window", modal, 2),
            (allowed, "Ctrl+w", normal, 1),
            (allowed, "save_as", modal, 2),
        ):
            with self.assertRaises(Stop):
                router._extra(dict(op="command", command=command), rights, records, wid)
        for text in ("", "a\nb", "a\tb", "a" * 65, "Ctrl+s", "\x1b", "Home"):
            with self.assertRaises(Stop):
                router._extra(dict(op="type", ref="test", text=text), allowed, normal, 1)
        router.current._scan.assert_not_called()
        self.assertEqual(
            router._extra(dict(op="command", command="cancel"), allowed, modal, 2)[0], "XTEST"
        )

    def test_only_the_original_nonmodal_dialog_supports_legacy_plans(self):
        router = windows.Windows.__new__(windows.Windows)
        router.launch_identity = ("launch", "Preferences")
        win = row(active=True) | dict(title="Preferences", dialog=True)
        router._refresh = Mock(return_value=({"active_ref": "launch"}, {1: win}, 1))
        router._delegate = Mock(return_value=dict(_nonce="private"))
        request = dict(command="plan", job=dict(op="click", target="Keyboard"))
        self.assertEqual(router.handle(request)["window_ref"], "launch")
        for delta in (dict(title="Confirm"), dict(modal=True), dict(parent=2)):
            router._refresh.return_value = ({"active_ref": "launch"}, {1: win | delta}, 1)
            with self.assertRaises(Stop):
                router.handle(request)
        router._refresh.return_value = ({"active_ref": "new"}, {1: win}, 1)
        with self.assertRaises(Stop):
            router.handle(request)
        router._delegate.assert_called_once()

    def test_observation_can_follow_focus_transition_but_never_resend(self):
        router = windows.Windows.__new__(windows.Windows)
        first = ({"active_ref": "one"}, {1: row(active=True)}, 1)
        next_view = ({"active_ref": "two"}, {1: row(), 2: row(1, True, True)}, 2)
        router._refresh = Mock(side_effect=[first, next_view, next_view])
        router._delegate = Mock(
            side_effect=[windows.FocusChanged("changed"), dict(title="Replace")]
        )
        self.assertEqual(router.handle(dict(command="observe"))["window_ref"], "two")
        self.assertEqual(router._delegate.call_count, 2)
        router._refresh = Mock(return_value=first)
        router._delegate = Mock(side_effect=windows.FocusChanged("changed"))
        router.pending = ("nonce", time.monotonic() + 10, None)
        with self.assertRaises(Stop):
            router.handle(dict(command="execute", nonce="nonce"))
        router._delegate.assert_called_once()
        self.assertIsNone(router.pending)
        router._delegate = Mock(side_effect=Stop("protected window"))
        with self.assertRaises(Stop):
            router.handle(dict(command="observe"))
        router._delegate.assert_called_once()

    def test_unmapped_handles_are_retired(self):
        router = windows.Windows.__new__(windows.Windows)
        router.refs = {1: "old", 2: "keep", 3: "old3"}
        d = Mock()
        router.desk = SimpleNamespace(d=d)
        d.pending_events.side_effect = [2, 1, 0]
        d.next_event.side_effect = [
            SimpleNamespace(type=t, window=SimpleNamespace(id=n))
            for n, t in ((1, windows.X.UnmapNotify), (3, windows.X.DestroyNotify))
        ]
        router._event_guard()
        self.assertEqual(router.refs, {2: "keep"})

    def test_provider_interruption_discards_scan_but_never_reuses_a_ref(self):
        router = windows.Windows.__new__(windows.Windows)
        router.current = Mock()
        router._refresh = Mock(return_value=({"active_ref": "one"}, {1: row(active=True)}, 1))
        exc = controls.InspectionInterrupted("unstable provider")
        router._delegate = Mock(side_effect=[exc, dict(title="Ready")])
        with patch.object(windows.time, "sleep"):
            self.assertEqual(router.handle(dict(command="observe"))["title"], "Ready")
        self.assertTrue(router.bridge_seen and router.current.seen_bridge)
        self.assertEqual(router._delegate.call_count, 2)
        router._delegate = Mock(side_effect=exc)
        with self.assertRaises(controls.InspectionInterrupted):
            router.handle(dict(command="read", ref="old"))
        router._delegate.assert_called_once()


class Collection(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.out = home / "out"
        self.out.mkdir()
        self.file = home / "report.md"
        self.data = "原文\n".encode()
        self.digest = hashlib.sha256(self.data).hexdigest()
        self.file.write_bytes(self.data)
        mock = patch.object(Path, "home", return_value=home)
        mock.start()
        self.addCleanup(mock.stop)

    def test_exact_utf8_no_overwrite(self):
        for name, digest in (
            ("../report.md", self.digest),
            ("report.md", "a" * 64),
            ("report.exe", self.digest),
            ("/report.md", self.digest),
            ("report.md", "fake"),
        ):
            with self.assertRaises(Stop):
                windows.collect(self.out, name, digest)
        self.assertEqual(list(self.out.iterdir()), [])
        result = windows.collect(self.out, self.file.name, self.digest)
        self.assertEqual(Path(result["file"]).read_bytes(), self.data)
        self.assertEqual(result["bytes"], len(self.data))
        with self.assertRaises(Stop):
            windows.collect(self.out, self.file.name, self.digest)

    def test_invalid_utf8_or_excess_size(self):
        for data in (b"", b"\xff", b"x" * (windows.MAX_DOCUMENT + 1)):
            self.file.write_bytes(data)
            with self.assertRaises(Stop):
                windows.collect(self.out, self.file.name, hashlib.sha256(data).hexdigest())
        self.assertFalse((self.out / self.file.name).exists())

    def test_poll_only_until_exact_bytes_are_present(self):
        self.assertIsNone(windows.saved_document("pending.md", self.digest))
        for data in (b"", self.data[:2], b"wrong\n"):
            self.file.write_bytes(data)
            self.assertIsNone(windows.saved_document(self.file.name, self.digest))
        self.file.write_bytes(self.data)
        self.assertEqual(windows.saved_document(self.file.name, self.digest), self.data)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_no_symlinks_hardlinks_or_special_files(self):
        link = self.file.with_name("link.md")
        link.symlink_to(self.file)
        with self.assertRaises(Stop):
            windows.collect(self.out, link.name, self.digest)
        other = self.file.with_name("other.md")
        other.hardlink_to(self.file)
        with self.assertRaises(Stop):
            windows.collect(self.out, self.file.name, self.digest)
        os.mkfifo(self.file.with_name("pipe.md"))
        with self.assertRaises(Stop):
            windows.collect(self.out, "pipe.md", self.digest)
        self.assertEqual(list(self.out.iterdir()), [])


class FocusedKeys(unittest.TestCase):
    def test_must_be_empty_focused_field_and_stop_at_first_divergence(self):
        win, node, app = Mock(), Mock(), Mock()
        app._winback_controls = (None, {"field": (node,)})
        entry = dict(
            path="field", focused=True, enabled=True, visible=True, multiline=False, actions=["set"]
        )
        for key, val in (
            ("visible", False),
            ("enabled", False),
            ("multiline", True),
            ("focused", False),
            ("actions", []),
        ):
            with self.assertRaises(Stop):
                controls.focused_input(win, app, {**entry, key: val}, "ab", submit=True)
        with (
            patch.object(controls.access, "_pump"),
            patch.object(controls.access, "_guard"),
            patch.object(controls, "_protect"),
            patch.object(controls, "_read") as read,
        ):
            read.return_value = "existing"
            with self.assertRaises(Stop):
                controls.focused_input(win, app, entry, "ab", submit=True)
            win.type_ascii.assert_not_called()
            read.side_effect = ["", "", "unexpected"]
            with self.assertRaises(Stop):
                controls.focused_input(win, app, entry, "ab", submit=True)
            win.type_ascii.assert_called_once_with("a", pause=0.035)
