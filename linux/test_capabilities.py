"""Read-only diagnostic and live routing regression tests with no desktop access."""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image
from winback import access, capabilities
from winback.adapter import Target
from winback.desktop import Stop


def frame():
    image = Image.new("RGB", (120, 90), "white")
    image.putpixel((1, 1), (0, 0, 0))
    return image


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        self.window = Mock()
        self.window.proc.pid = 42
        self.window.w.id = 101
        self.window.desk.name = ":215"
        self.window.title.return_value = "Local example"
        self.window.is_active.return_value = True
        self.window.image.return_value = frame()
        self.target = Target(self.window, allow_input=True)
        self.target._app = object()
        self.hit = dict(word="ORDERS", confidence=91.4, box=[22, 31, 48, 17])
        self.tree = [
            dict(role="button", name="ORDERS", enabled=True, actions=["Click"], editable=False)
        ]

    def test_diagnostic_cannot_mutate(self):
        with patch.dict(os.environ, {"WB_PROBE_ONLY": "1"}):
            with self.assertRaises(Stop):
                access.set_text(None, "blocked")
            with self.assertRaises(Stop):
                access.press(None, "blocked")

    def test_same_window_different_measured_routes(self):
        with (
            patch.object(access, "inventory", return_value=(self.tree, 3, True)),
            patch.object(access, "button_available", side_effect=[True, False, Stop("disabled")]),
            patch("winback.adapter.recognize", return_value=[self.hit]),
            patch.object(access, "press") as press,
        ):
            for wanted in ("AT-SPI", "OCR + XTEST", "STOP"):
                report = capabilities.inspect_target(self.target, "ORDERS")
                self.assertEqual(report["recommendation"]["route"], wanted)
                self.assertFalse(report["recommendation"]["verified_action"])
                self.assertEqual(report["steps"], [])
                json.dumps(report)
            press.assert_not_called()
        self.window.click.assert_not_called()
        self.window.chord.assert_not_called()

    def test_partial_tree_never_proves_absence(self):
        with (
            patch.object(access, "inventory", return_value=([], 400, False)),
            patch("winback.adapter.recognize", return_value=[self.hit]),
            patch.object(access, "button_available") as button,
        ):
            report = capabilities.inspect_target(self.target, "ORDERS")
            self.assertEqual(report["atspi"]["status"], "partial")
            self.assertEqual(report["recommendation"]["route"], "STOP")
            button.assert_not_called()

    def test_independent_screenshot_without_ocr(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.object(access, "inventory", side_effect=access.NoBridge("missing")),
            patch("winback.adapter.recognize", side_effect=FileNotFoundError),
        ):
            report = capabilities.inspect_target(self.target, "ORDERS", out=Path(directory))
            self.assertFalse(report["ocr"]["available"])
            self.assertEqual(report["recommendation"]["route"], "STOP")
            image = (Path(directory) / "probe.png").read_bytes()
            self.assertEqual(report["screenshot"]["sha256"], hashlib.sha256(image).hexdigest())

    def test_visual_refusal_before_click(self):
        changed = frame()
        changed.putpixel((2, 2), (8, 8, 8))
        for words, final in (
            ([self.hit, self.hit], frame()),
            ([dict(self.hit, confidence=74.99)], frame()),
            ([dict(self.hit, box=[-1, 0, 3, 3])], frame()),
            ([self.hit], changed),
        ):
            self.window.image.side_effect = [frame(), final]
            with (
                patch.object(access, "button_available", return_value=False),
                patch("winback.adapter.recognize", return_value=words),
                patch.object(capabilities, "input_evidence", return_value={}),
                self.assertRaises(Stop),
            ):
                self.target.invoke("ORDERS", visual_clicks=2)
            self.window.click.assert_not_called()

    def test_current_action_cannot_use_old_recommendation(self):
        with (
            patch.object(access, "inventory", return_value=(self.tree, 3, True)),
            patch.object(access, "button_available", side_effect=[True, Stop("no longer enabled")]),
            patch("winback.adapter.recognize", return_value=[self.hit]),
            patch.object(access, "press") as press,
        ):
            info = capabilities.inspect_target(self.target, "ORDERS")
            self.assertEqual(info["recommendation"]["route"], "AT-SPI")
            with self.assertRaises(Stop):
                self.target.invoke("ORDERS", visual_clicks=2)
            press.assert_not_called()
            self.window.click.assert_not_called()


if __name__ == "__main__":
    unittest.main()
