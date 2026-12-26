"""Regression tests. No connection to a desktop or D-Bus is required."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from winback import access
from winback.adapter import Target, unique_word
from winback.desktop import Desktop, Stop, Window
from winback.runner import environment, validate


class GuardTests(unittest.TestCase):
    def test_route_change_refused_before_side_effect(self):
        for state, reviewed in [("missing", "AT-SPI"), ("available", "OCR + XTEST")]:
            win = unittest.mock.Mock()
            target = Target(win, allow_input=True)
            with (
                patch("winback.adapter.capabilities.button_state", return_value=state),
                patch.object(access, "press") as press,
            ):
                with self.assertRaises(Stop):
                    target.invoke("ORDERS", visual_clicks=2, expected_route=reviewed)
                press.assert_not_called()
                win.click.assert_not_called()
                win.image.assert_not_called()

    def test_probe_keyboard_and_pointer_refused(self):
        desk = unittest.mock.Mock(read_only=True)
        win = Window(desk, None, None)
        with self.assertRaises(Stop):
            win.chord("s")
        with self.assertRaises(Stop):
            win.click(12, 13)
        desk.d.sync.assert_not_called()

    def test_reject_default_displays(self):
        for screen in (":0", ":1", ":99", "localhost:215", "", ":0.0"):
            with patch.dict(os.environ, {"DISPLAY": screen, "WB_VIRTUAL": "1"}):
                with self.assertRaises(Stop):
                    Desktop()

    def test_clean_environment(self):
        with tempfile.TemporaryDirectory() as base:
            env = environment(Path(base))
        for key in (
            "DISPLAY",
            "WAYLAND_DISPLAY",
            "DBUS_SESSION_BUS_ADDRESS",
            "XAUTHORITY",
            "AT_SPI_BUS_ADDRESS",
            "SESSION_MANAGER",
        ):
            self.assertNotIn(key, env)

    def test_no_partial_input(self):
        window = Window(None, None, None)
        with self.assertRaises(Stop):
            window.type_ascii("valid-name!")

    def test_invalid_drag_stops_before_move(self):
        win = Window(None, None, None)
        with (
            patch.object(win, "point", side_effect=Stop("bounds")),
            patch.object(win, "move") as move,
        ):
            with self.assertRaises(Stop):
                win.drag(12, 20, 50000, 50000)
            move.assert_not_called()

    def test_plan_rejection(self):
        for bad in (
            None,
            {},
            {"op": "folder", "name": "../bad"},
            {"op": "write", "text": "\x00"},
            {"op": "write", "text": "a", "cmd": "other"},
            {"op": "multiply", "a": True, "b": 2},
            {"op": "rectangle", "end": [0, 3]},
            {"op": "open", "url": "any"},
        ):
            with self.assertRaises(ValueError):
                validate(bad)

    def test_word_must_be_unambiguous(self):
        sample = dict(word="ORDERS", confidence=95)
        for words in (
            [],
            [sample, sample],
            [dict(sample, confidence=73)],
            [dict(sample, word="ORDERS2")],
        ):
            with self.assertRaises(Stop):
                unique_word(words, "ORDERS")
        self.assertEqual(unique_word([sample], "ORDERS"), sample)

    def test_no_visual_retry_after_semantic_action(self):
        win = unittest.mock.Mock()
        target = Target(win, allow_input=True)
        target._app = object()
        with (
            patch.object(access, "button_available", return_value=True),
            patch.object(access, "press", side_effect=Stop("unknown outcome")) as press,
        ):
            with self.assertRaises(Stop):
                target.invoke("Save", visual_clicks=1)
            press.assert_called_once()
            win.image.assert_not_called()
            win.click.assert_not_called()

    def test_no_input_without_permission(self):
        win = unittest.mock.Mock()
        target = Target(win)
        target._app = object()
        with patch.object(access, "button_available", return_value=False):
            with self.assertRaises(Stop):
                target.invoke("ORDERS", visual_clicks=2)
            win.click.assert_not_called()
            win.image.assert_not_called()


if __name__ == "__main__":
    unittest.main()
