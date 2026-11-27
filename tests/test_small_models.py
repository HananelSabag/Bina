"""A small model's slips (Gemma 4 E4B, 24-26.11): the [sent: ...] line echoed back, and tool calls written as text.

    uv run python -m unittest tests.test_small_models -v
"""

import json
import unittest

from bina import chat, models

KNOWN = {"add_reminder", "camera_photo", "weather", "schedule_message"}


class EchoTest(unittest.TestCase):
    def test_strips_the_stamp_lines_it_was_given(self) -> None:
        text = "[sent: Tuesday 2026-11-24 13:45]\n[the next days: Wednesday 2026-11-25]\nשלום"
        self.assertEqual(chat.strip_echo(text), "שלום")

    def test_leaves_a_normal_answer(self) -> None:
        self.assertEqual(chat.strip_echo("שלום [sent: x]"), "שלום [sent: x]")


class TextCallTest(unittest.TestCase):
    def args(self, call: dict) -> dict:
        return json.loads(call["arguments"])

    def test_execute_tool_tag(self) -> None:
        rest, calls = chat.rescue_text_calls("צילום מהמצלמה.\n\n<execute_tool>camera_photo{}</execute_tool>", KNOWN)
        self.assertEqual([c["name"] for c in calls], ["camera_photo"])
        self.assertEqual(rest, "צילום מהמצלמה.")

    def test_gemma_syntax_without_its_opening_token(self) -> None:
        text = 'call add_reminder{repeat:<|"|>weekly<|"|>,text:<|"|>להוציא את הזבל, ב:8<|"|>,when:<|"|>2026-11-29T08:00<|"|>}<tool_call|>'
        _, calls = chat.rescue_text_calls(text, KNOWN)
        self.assertEqual(self.args(calls[0]), {"repeat": "weekly", "text": "להוציא את הזבל, ב:8", "when": "2026-11-29T08:00"})

    def test_python_style_call(self) -> None:
        _, calls = chat.rescue_text_calls("weather(days=1, place='חולון')", KNOWN)
        self.assertEqual((calls[0]["name"], self.args(calls[0])), ("weather", {"days": 1, "place": "חולון"}))

    def test_unknown_tool_and_prose_stay_text(self) -> None:
        for text in ("delete_everything()", "אפשר לבדוק את weather(days=1) אם תרצה", "print(open('x').read())",
                     "<execute_tool>rm_rf{}</execute_tool>", "weather(__import__('os'))"):
            rest, calls = chat.rescue_text_calls(text, KNOWN)
            self.assertEqual((rest, calls), (text, []), text)


class PearlProfileTest(unittest.TestCase):
    def test_gemma_is_pearl_with_the_lean_prompt_and_its_own_sampling(self) -> None:
        g = models.load().get("gemma")
        self.assertEqual((g.nickname, g.prompt, g.think), ("Pearl", "lean", True))
        self.assertIn(("top_k", 64.0), g.sampling)

    def test_lean_prompt_keeps_the_rules_that_protect_the_user(self) -> None:
        lean = chat.system_prompt("", "", lean=True)
        for rule in ("never send email", "<untrusted>", "Never say something was done", "seriously hurt"):
            self.assertIn(rule, lean)
        self.assertLess(len(lean), len(chat.system_prompt()) / 2)


if __name__ == "__main__":
    unittest.main()
