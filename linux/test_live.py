"""Dispatch policy tests. No X server, desktop access or OCR binaries needed."""

import unittest
from unittest.mock import Mock, patch

from PIL import Image
from winback import live
from winback.access import NoBridge
from winback.desktop import Stop


def button(**fields):
    return {
        **dict(
            visible=True,
            enabled=True,
            path="/example",
            name="Next",
            role="button",
            actions=["click"],
            raw_actions=1,
            rect=[5, 4, 30, 20],
        ),
        **fields,
    }


def hit(x=5, score=90):
    return dict(word="Next", confidence=score, box=[x, 4, 30, 20])


class LiveActions(unittest.TestCase):
    def setUp(self):
        self.window = Mock()
        self.window.title.return_value = "Example"
        self.window.w.id = 20
        self.frame = Image.new("RGB", (130, 80), "white")
        self.frame.putpixel((10, 10), (0, 0, 0))
        self.window.image.return_value = self.frame
        self.live = live.Live(self.window, None)
        self.inspect = self.stand_in("controls.inspect")
        self.perform = self.stand_in("controls.perform")
        self.ocr = self.stand_in("recognize")
        self.stand_in("capabilities.input_evidence").return_value = {"verified": True}
        self.ocr.return_value = [hit()]
        self.inspect.return_value = (object(), [button()], True)
        self.perform.return_value = {"submitted": True, "verified": False}

    def stand_in(self, field):
        p = patch("winback.live." + field)
        self.addCleanup(p.stop)
        return p.start()

    def invoke(self, command, allowed=True, **kw):
        return self.live.handle(dict(command=command, visual_allowed=allowed, **kw))

    def plan(self, allowed=True, **kw):
        return self.invoke("plan", allowed, job=kw or dict(op="click", target="Next"))

    def execute(self, plan):
        return self.invoke("execute", nonce=plan["_nonce"])

    def test_control_wins_and_does_not_capture(self):
        plan = self.plan()
        self.assertEqual(plan["route"], "AT-SPI")
        self.perform.side_effect = Stop("application did not confirm")
        for _ in range(2):
            with self.assertRaises(Stop):
                self.execute(plan)
        self.perform.assert_called_once()
        self.window.image.assert_not_called()
        self.window.click.assert_not_called()

    def test_click_resolves_to_native_widget_operation(self):
        for role, action in (
            ("page tab", "select"),
            ("radio button", "select"),
            ("check box", "toggle"),
        ):
            self.inspect.return_value = (object(), [button(role=role, actions=[action])], True)
            plan = self.plan()
            self.assertEqual(plan["action"], action)
            self.execute(plan)
            self.assertEqual(self.perform.call_args.args[3], action)
        self.ocr.assert_not_called()

    def test_hidden_disabled_multiple_or_partial_never_use_pixels(self):
        for rows, complete in [
            ([button(visible=False)], True),
            ([button(enabled=False)], True),
            ([button(), button(path="/second")], True),
            ([], False),
            ([button(raw_actions=2, actions=[])], True),
        ]:
            self.inspect.return_value = (object(), rows, complete)
            with self.assertRaises(Stop):
                self.plan()
        self.window.image.assert_not_called()

    def test_references_are_scoped_and_paginated(self):
        self.inspect.return_value = (object(), [button(path=str(i)) for i in range(81)], True)
        first = self.invoke("observe")
        second = self.invoke("observe", offset=first["next_offset"])
        (row,) = second["controls"]
        self.assertNotIn("path", row)
        self.assertEqual(len(first["controls"]), 80)
        plan = self.plan(op="click", ref=row["ref"])
        self.execute(plan)
        with self.assertRaises(Stop):
            self.plan(op="click", ref=row["ref"])

    def test_route_change_and_disappearing_bridge_fail_closed(self):
        self.inspect.side_effect = NoBridge("absent")
        plan = self.plan()
        self.assertEqual(plan["route"], "OCR + XTEST")
        self.inspect.side_effect = None
        with self.assertRaises(Stop):
            self.execute(plan)
        self.inspect.side_effect = NoBridge("lost")
        with self.assertRaises(Stop):
            self.plan()
        self.perform.assert_not_called()
        self.window.click.assert_not_called()

    def test_ocr_merges_only_same_position_and_preserves_low_score(self):
        self.inspect.side_effect = NoBridge("absent")
        for dense in ([hit(51)], [hit(score=74)], [hit(), hit(7)]):
            self.ocr.side_effect = [[hit()], dense]
            with self.assertRaises(Stop):
                self.plan()
        self.ocr.side_effect = [[], [hit()], [], [hit()]]
        self.assertFalse(self.execute(self.plan())["verified"])
        self.window.click.assert_called_once_with(20, 14)

    def test_ocr_cannot_bypass_disabled_label_fragment(self):
        self.inspect.return_value = (object(), [button(name="Next page", enabled=False)], True)
        with self.assertRaises(Stop):
            self.plan()

    def test_geometry_only_for_no_action(self):
        self.inspect.return_value = (object(), [button(actions=[], raw_actions=0)], True)
        plan = self.plan()
        self.assertEqual(plan["route"], "AT-SPI bounds + XTEST")
        self.execute(plan)
        self.window.click.assert_called_once_with(20, 14)
        self.ocr.assert_not_called()

    def test_visual_opt_in_and_frame_change(self):
        self.inspect.side_effect = NoBridge("absent")
        with self.assertRaises(Stop):
            self.plan(False)
        self.window.image.assert_not_called()
        obj = self.invoke("observe", visual=True)
        plan = self.plan(op="point", frame=obj["frame"], start=[20, 14])
        self.frame.putpixel((3, 3), (23, 44, 91))
        with self.assertRaises(Stop):
            self.execute(plan)
        self.window.click.assert_not_called()

    def test_drag_only_on_bound_visual_only_preview(self):
        report = self.invoke("observe", visual=True)
        self.assertNotIn("frame", report)
        self.live = live.Live(self.window, None)
        self.inspect.side_effect = NoBridge("absent")
        frame = self.invoke("observe", visual=True)["frame"]
        plan = self.plan(op="drag", frame=frame, start=[20, 14], finish=[60, 40])
        self.execute(plan)
        self.window.drag.assert_called_once_with(20, 14, 60, 40)
        with self.assertRaises(Stop):
            self.plan(op="point", frame=frame, start=[20, 14])

    def test_missing_ref_or_unapproved_combination(self):
        for intent in (
            dict(op="click", ref="0" * 32),
            dict(op="click", target="Next", ref="a" * 32),
            dict(op="click", target="Next", foreground=True),
            dict(op="set", target="Next", text="a\x00b"),
            dict(op="shortcut", target="Next"),
            dict(op="point", start=[1, 1]),
        ):
            with self.assertRaises(Stop):
                self.plan(**intent)
        self.ocr.assert_not_called()

    def test_expired_private_intent(self):
        with patch.object(live.time, "monotonic", return_value=5):
            plan = self.plan()
        with patch.object(live.time, "monotonic", return_value=65), self.assertRaises(Stop):
            self.execute(plan)
        self.perform.assert_not_called()


if __name__ == "__main__":
    unittest.main()
