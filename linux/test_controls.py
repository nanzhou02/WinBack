"""Deterministic AT-SPI guard and dispatch tests. No connection to a desktop."""

import json
import os
import unittest
from unittest.mock import Mock, patch

from winback import access, controls
from winback.access import Atspi
from winback.desktop import Stop

S = Atspi.StateType
R = Atspi.Role


def widget(name, role, path, actions=()):
    node = Mock(path=path, app="bridge")
    node.get_role.return_value = role
    node.get_role_name.return_value = role.value_nick
    node.get_name.return_value = name
    node.get_process_id.return_value = 23
    node.get_attributes.return_value = {}
    node.states = {S.SHOWING, S.VISIBLE, S.ENABLED, S.SENSITIVE}
    node.get_state_set.return_value.contains.side_effect = node.states.__contains__
    node.get_action_iface.return_value = node if actions else None
    node.get_n_actions.return_value = len(actions)
    node.get_action_name.side_effect = actions.__getitem__
    node.get_text_iface.return_value = None
    node.get_editable_text_iface.return_value = None
    node.get_selection_iface.return_value = None
    node.get_extents.return_value = Mock(x=28, y=36, width=32, height=18)
    node.children = []
    node.get_child_count.side_effect = node.children.__len__
    node.get_child_at_index.side_effect = node.children.__getitem__
    return node


class ControlTests(unittest.TestCase):
    def setUp(self):
        self.window = Mock()
        self.window.desk.read_only = False
        self.window.proc.pid = 23
        self.window.title.return_value = "Test"
        self.window.origin.return_value = (20, 18)
        self.window.w.get_geometry.return_value = Mock(width=400, height=280)
        self.app = widget("app", R.APPLICATION, "/root")
        self.app._winback_identity = (23, 91)
        self.app._winback_frame = "/top"
        self.frame = widget("Test", R.FRAME, "/top")
        self.app.children.append(self.frame)
        self.button = widget("Launch", R.PUSH_BUTTON, "/launch", ("SetFocus", "Press"))
        self.frame.children.append(self.button)
        self.root = Mock(return_value=self.app)
        for context in (
            patch.object(access, "root", self.root),
            patch.object(access, "_identity", return_value=(23, 91)),
            patch.object(access, "_pump"),
            patch.dict(os.environ, WB_PROBE_ONLY="0"),
        ):
            context.start()
            self.addCleanup(context.stop)

    def row(self, node):
        app, rows, complete = controls.inspect(self.window)
        self.assertTrue(complete)
        self.assertIs(app, self.app)
        json.dumps(rows)
        return next(row for row in rows if row["path"] == node.path)

    def run_action(self, row, op, text=None):
        return controls.perform(self.window, self.app, row, op, text)

    def test_incomplete_or_missing_bridge(self):
        with patch.object(controls, "_LIMIT", 1):
            app, _, complete = controls.inspect(self.window)
        self.assertFalse(complete)
        with self.assertRaises(Stop):
            controls.perform(self.window, app, dict(path=self.button.path), "click")
        self.root.side_effect = access.NoBridge("missing")
        with self.assertRaises(access.NoBridge):
            controls.inspect(self.window)
        self.button.do_action.assert_not_called()

    def test_disabled_and_hidden_named_controls_are_retained(self):
        for state, key in ((S.SHOWING, "visible"), (S.SENSITIVE, "enabled")):
            self.button.states.remove(state)
            row = self.row(self.button)
            self.assertEqual(row["name"], "Launch")
            self.assertFalse(row[key])
            with self.assertRaises(Stop):
                self.run_action(row, "click")
            self.button.states.add(state)
        self.button.do_action.assert_not_called()

    def test_protected_frame_fails_before_reading_protected_name(self):
        secret = widget("never read", R.PASSWORD_TEXT, "/secret")
        secret.states.remove(S.SHOWING)
        self.frame.children.append(secret)
        for role in (R.PASSWORD_TEXT, R.TEXT):
            secret.get_role.return_value = role
            secret.get_attributes.return_value = {"text-input-type": "password"}
            with self.assertRaises(Stop):
                controls.inspect(self.window)
        secret.get_name.assert_not_called()

    def test_focus_never_selected_and_click_is_not_verified(self):
        row = self.row(self.button)
        self.assertEqual(row["raw_actions"], 2)
        self.assertEqual(row["rect"], [8, 18, 32, 18])
        self.assertEqual(self.run_action(row, "click"), {"submitted": True, "verified": False})
        with self.assertRaises(Stop):
            self.run_action(row, "click")
        self.button.do_action.assert_called_once_with(1)
        self.window.click.assert_not_called()

    def test_ambiguous_or_focus_only_action_is_never_dispatched(self):
        for names in [("Press", "Toggle"), ("SetFocus",), ("Increase",)]:
            self.button.get_action_name.side_effect = names.__getitem__
            self.button.get_n_actions.return_value = len(names)
            row = self.row(self.button)
            self.assertNotIn("click", row["actions"])
            with self.assertRaises(Stop):
                self.run_action(row, "click")
        self.button.do_action.assert_not_called()

    def test_changed_control_and_probe_are_blocked(self):
        row = self.row(self.button)
        with patch.dict(os.environ, WB_PROBE_ONLY="1"), self.assertRaises(Stop):
            self.run_action(row, "click")
        with self.assertRaises(Stop):
            controls.perform(Mock(), self.app, row, "click")
        self.button.get_name.return_value = "Changed"
        with self.assertRaises(Stop):
            self.run_action(row, "click")
        self.button.do_action.assert_not_called()

    def test_text_verification_and_read(self):
        field = widget("Message", R.TEXT, "/text", ("activate",))
        self.frame.children.append(field)
        field.states.add(S.EDITABLE)
        field.get_text_iface.return_value = field
        field.get_editable_text_iface.return_value = field
        value = "例\n📝"
        with self.assertRaises(Stop):
            self.run_action(self.row(field), "set", value)
        field.set_text_contents.assert_not_called()
        field.states.add(S.MULTI_LINE)
        with patch.object(controls, "Atspi") as provider:
            # UTF-16 code units, followed by a scalar count, then a partial read.
            provider.Text.get_character_count.side_effect = [4, 3, 5]
            provider.Text.get_text.return_value = value
            row = self.row(field)
            self.assertEqual(row["actions"], ["read", "set"])
            self.assertTrue(self.run_action(row, "set", value)["verified"])
            self.assertEqual(self.run_action(self.row(field), "read")["text"], value)
            with self.assertRaises(Stop):
                self.run_action(self.row(field), "read")
        field.set_text_contents.assert_called_once_with(value)
        field.do_action.assert_not_called()

    def test_toggle_checks_outcome_and_never_repeats(self):
        box = widget("Run", R.CHECK_BOX, "/box", ("Click",))
        self.frame.children.append(box)
        box.do_action.side_effect = lambda _: box.states.add(S.CHECKED) or True
        self.assertTrue(self.run_action(self.row(box), "toggle")["verified"])
        with patch("winback.controls.time.monotonic", side_effect=[0, 1]), self.assertRaises(Stop):
            self.run_action(self.row(box), "toggle")
        self.assertEqual(box.do_action.call_count, 2)
        self.window.click.assert_not_called()

    def test_parent_selection_and_rejection(self):
        item = widget("Pick", R.LIST_ITEM, "/item")
        item.states.add(S.SELECTABLE)
        self.frame.children.append(item)
        self.frame.get_selection_iface.return_value = self.frame
        self.frame.select_child.side_effect = lambda _: item.states.add(S.SELECTED) or True
        self.assertTrue(self.run_action(self.row(item), "select")["verified"])
        self.assertFalse(self.run_action(self.row(item), "select")["submitted"])
        self.frame.select_child.assert_called_once_with(1)
        self.button.do_action.return_value = False
        with self.assertRaises(Stop):
            self.run_action(self.row(self.button), "click")
        self.button.do_action.assert_called_once_with(1)


if __name__ == "__main__":
    unittest.main()
