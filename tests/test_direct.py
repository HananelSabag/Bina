"""Tools run straight from the app (direct.py, 30.11): the catalog, the arguments, and when the owner sees the card."""
import asyncio
import json
import unittest

from bina import direct
from bina.tools import Level, default_toolbox
from bina.tools.computer import RunCommand


class CatalogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.box = default_toolbox()

    def test_every_entry_is_a_real_tool_with_a_real_field(self) -> None:
        for e in direct.CATALOG:
            t = self.box.tools.get(e.name)
            self.assertIsNotNone(t, e.name)
            self.assertIn(e.mode, ("none", "text", "model"), e.name)
            if e.mode == "text":
                self.assertIn(e.field, t.args.model_json_schema()["properties"], e.name)
            if e.mode == "none":
                self.assertFalse(t.args.model_json_schema().get("required"), f"{e.name} needs arguments")

    def test_a_tool_switched_off_is_not_listed(self) -> None:
        self.box.set_disabled({"weather"})
        names = {x["name"] for x in direct.catalog(self.box)}
        self.assertNotIn("weather", names)
        self.assertIn("ask_claude", names)
        with self.assertRaises(direct.DirectError):
            direct.entry_tool(self.box, "weather")

    def test_text_is_the_argument_word_for_word(self) -> None:
        e = direct.BY_NAME["run_command"]
        self.assertEqual(direct.text_args(e, "  ipconfig /all "), {"command": "ipconfig /all"})
        self.assertEqual(direct.text_args(direct.BY_NAME["take_screenshot"], "whatever"), {})
        self.assertEqual(direct.text_args(direct.BY_NAME["find_notes"], ""), {})

    def test_the_approval_rule_matches_the_chat(self) -> None:
        cmd = self.box.tools["run_command"]
        self.assertFalse(direct.needs_ok(cmd, RunCommand(command="ipconfig")))  # read-only: no card in the chat either
        self.assertTrue(direct.needs_ok(cmd, RunCommand(command="Remove-Item C:\\x")))
        self.assertTrue(direct.needs_ok(self.box.tools["ask_claude"], self.box.tools["ask_claude"].args(question="שאלה ארוכה מספיק")))
        self.assertEqual(self.box.tools["weather"].level, Level.READ)

    def test_bad_arguments_say_what_is_missing(self) -> None:
        with self.assertRaises(direct.DirectError):
            direct.checked(self.box, self.box.tools["weather"], {})


class FillTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tool = default_toolbox().tools["add_reminder"]

    def test_the_model_gets_only_this_tool_and_must_call_it(self) -> None:
        seen = {}

        async def post(body: dict) -> dict:
            seen.update(body)
            call = {"function": {"name": "add_reminder", "arguments": json.dumps({"text": "להתקשר לבנק", "when": "2026-12-01T09:00"})}}
            return {"choices": [{"message": {"content": "", "tool_calls": [call]}}]}

        args = asyncio.run(direct.fill("http://x", self.tool, "מחר ב-9 להתקשר לבנק", "[now] ", post))
        self.assertEqual(args["text"], "להתקשר לבנק")
        self.assertEqual([t["function"]["name"] for t in seen["tools"]], ["add_reminder"])
        self.assertEqual(seen["tool_choice"], "required")

    def test_a_call_written_as_text_is_rescued(self) -> None:
        """Gemma writes the call in its text; the chat's rescue reads it (30.11: this path crashed with a KeyError)."""
        async def post(body: dict) -> dict:
            return {"choices": [{"message": {"content": 'add_reminder(text="להתקשר לבנק", when="2026-12-01T09:00")'}}]}

        args = asyncio.run(direct.fill("http://x", self.tool, "מחר ב-9 להתקשר לבנק", "", post))
        self.assertEqual(args["when"], "2026-12-01T09:00")

    def test_no_call_is_a_plain_error(self) -> None:
        async def post(body: dict) -> dict:
            return {"choices": [{"message": {"content": "בטח, אקבע לך"}}]}

        with self.assertRaises(direct.DirectError):
            asyncio.run(direct.fill("http://x", self.tool, "משהו", "", post))


if __name__ == "__main__":
    unittest.main()
