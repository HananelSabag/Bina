import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bina import calllog


class CallLogTest(unittest.TestCase):
    def test_rolling_prompt_and_new_month_are_reconstructible(self) -> None:
        def messages(*texts: str) -> list[dict]:
            return [{"role": "user", "content": text} for text in texts]

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            log = calllog.CallLog(folder)

            def write(body: list[dict]) -> None:
                log.write(conversation_id="synthetic", step=0, profile="smart", think=False, messages=body,
                          tools=None, content="", reasoning="", tool_calls=[], stats={}, stopped=False)

            first, longer, shifted = messages("a", "b"), messages("a", "b", "c"), messages("b", "c", "d")
            with patch("bina.calllog.time.strftime", return_value="2026-11"):
                write(first)
                write(longer)
                write(shifted)
            with patch("bina.calllog.time.strftime", return_value="2026-12"):
                write(shifted)

            november = calllog.read(folder, "2026-11")
            self.assertEqual([r["after"] for r in november], [0, 2, 0])
            self.assertEqual([r["messages"] for r in calllog.full_prompts(november)], [first, longer, shifted])
            self.assertEqual(calllog.read(folder, "2026-12")[0]["messages"], shifted)
