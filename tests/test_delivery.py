"""Regression tests for accepting chats and publishing scheduled run results."""

import asyncio
import time
from contextlib import ExitStack

from test_agent import AgentBase, Script, call, say
from test_core import ServerBase


class ChatReceiptTest(ServerBase):
    def test_retry_after_reconnect_returns_the_exact_committed_message(self) -> None:
        payload = {"type": "chat.send", "request_id": "retry-one", "text": "השאלה המקורית"}
        with ExitStack() as sockets:
            first = self.connect()
            sockets.callback(first.__exit__, None, None, None)
            first.send_json(payload)
            receipt, _ = self.until(first, "chat.receipt")
            end, _ = self.until(first, "turn.end")
        self.assertTrue(receipt["accepted"])
        self.assertFalse(receipt["replayed"])
        self.assertEqual(end["request_id"], payload["request_id"])
        conv_id = receipt["conversation_id"]

        # Even if the new socket points at another conversation, this request was already saved.
        other = self.store.create_conversation("שיחה אחרת")
        with ExitStack() as sockets:
            retry = self.connect()
            sockets.callback(retry.__exit__, None, None, None)
            retry.send_json({**payload, "conversation_id": other["id"], "text": "עותק"})
            retry.send_json({"type": "ping"})
            _, events = self.until(retry, "pong")
        self.assertEqual(events, [{**receipt, "replayed": True}, {"type": "pong"}])
        self.assertEqual(self.store.get_conversation(conv_id)["title"], payload["text"])
        self.assertEqual(self.store.messages(other["id"]), [])
        self.assertEqual([(m["id"], m["role"]) for m in self.store.messages(conv_id)],
                         [(receipt["message_id"], "user"), (end["message"]["id"], "assistant")])
        self.assertEqual(self.store.messages(conv_id)[0]["content"], payload["text"])
        self.assertEqual(len(self.manager.ensured), 1)


class ConcurrentChatTest(ServerBase):
    def setUp(self) -> None:
        self.release = asyncio.Event()
        super().setUp()

    async def llm(self, base_url, messages, think, tools=None):
        yield say("תחילת תשובה. ")
        await asyncio.wait_for(self.release.wait(), timeout=8)
        yield say("סוף תשובה.")

    def test_busy_rejection_is_private_and_does_not_interrupt_the_owner(self) -> None:
        conv_id = self.store.create_conversation("שיחה משותפת")["id"]
        second_token = self.pair("second device")
        with ExitStack() as sockets:
            owner = self.connect()
            peer = self.connect(second_token)
            sockets.callback(owner.__exit__, None, None, None)
            sockets.callback(peer.__exit__, None, None, None)
            owner.send_json({"type": "chat.send", "conversation_id": conv_id, "request_id": "owner", "text": "ראשונה"})
            self.until(owner, "delta")
            try:
                peer.send_json({"type": "chat.send", "conversation_id": conv_id, "request_id": "peer", "text": "שנייה"})
                peer.send_json({"type": "ping"})
                _, events = self.until(peer, "pong")
                [rejection] = [event for event in events if event["type"] == "chat.receipt"]
                self.assertEqual((rejection["request_id"], rejection["accepted"]), ("peer", False))
                self.assertIn("עדיין עונה", rejection["message"])

                owner.send_json({"type": "ping"})
                _, owner_events = self.until(owner, "pong")
                self.assertFalse(any(e["type"] in ("error", "chat.receipt", "turn.end") for e in owner_events))
            finally:
                self.client.portal.call(self.release.set)
            end, _ = self.until(owner, "turn.end")
        self.assertEqual(end["request_id"], "owner")
        self.assertEqual(end["message"]["content"], "תחילת תשובה. סוף תשובה.")
        self.assertEqual([m["content"] for m in self.store.messages(conv_id) if m["role"] == "user"], ["ראשונה"])


class ScheduledResultTest(AgentBase):
    script = Script(
        [call("find_notes", {"limit": 999}), say("טקסט ביניים של הרצה שנכשלה.")],
        [say("הפעולה הושלמה בהצלחה.")],
        [call("find_notes", {"query": "דוגמה"}), say("טקסט ביניים של הרצה תקינה.")],
        [say("התוצאה הסופית של ההרצה.")],
    )

    def test_result_belongs_to_one_run_even_with_a_tool_failure_and_shared_chat(self) -> None:
        first = self.store.add_reminder("הרצה ראשונה", time.time() + 86_400, task="חפשי דוגמה בהערות")
        second = self.store.add_reminder("הרצה שנייה", time.time() + 86_400, task="חפשי דוגמה בהערות")
        with ExitStack() as sockets:
            ws = self.connect()
            sockets.callback(ws.__exit__, None, None, None)

            def run_now(reminder):
                res = self.client.post(f"/api/control/tasks/{reminder['id']}/run", headers=self.auth())
                self.assertEqual(res.status_code, 200, res.text)
                end, events = self.until(ws, "turn.end")
                return res.json()["run_id"], end, events

            failed_run, failure, failed_events = run_now(first)
            passed_run, success, _ = run_now(second)
        self.assertEqual(failure["message"]["content"], "הפעולה הושלמה בהצלחה.")
        self.assertTrue(any(event["type"] == "tool.result" and event["message"]["meta"]["status"] == "error"
                            for event in failed_events))
        shared = success["conversation_id"]
        self.assertEqual(failure["conversation_id"], shared)
        self.store.add_message(shared, "assistant", "תשובה רגילה בשיחה המשותפת.")
        self.store.rename_conversation(shared, "שם אחרי ההרצות")

        rows = {row["run_id"]: row for row in self.client.get("/api/control/tasks", headers=self.auth()).json()}
        self.assertEqual(rows[failed_run]["status"], "failed")
        self.assertIsNone(rows[failed_run]["result"])
        self.assertIn("חיפוש בהערות", rows[failed_run]["last_error"])
        self.assertEqual(rows[passed_run]["status"], "succeeded")
        self.assertEqual(rows[passed_run]["result"], success["message"]["content"])
        inbox = self.client.get("/api/bina", headers=self.auth()).json()["sent"]
        self.assertCountEqual([(e["key"], e["body"]) for e in inbox],
                              [(f"task-run-{failed_run}", rows[failed_run]["last_error"]),
                               (f"task-run-{passed_run}", rows[passed_run]["result"])])
