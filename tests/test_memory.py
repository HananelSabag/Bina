"""Memory suggestions (phase 4): what the model proposes is checked in code, conversations are
reviewed once they go quiet and only again after new messages, and nothing reaches the memory bank
until the user accepts it.

    uv run python -m unittest discover -s tests -p test_memory.py -v
"""

import asyncio
import json
import time
import unittest
from unittest import mock

import httpx
from bina import memory_review as mr
from bina.store import Store
from test_core import ServerBase

BANK = [{"id": 3, "text": "דני שותה קפה שחור בלי סוכר"}, {"id": 7, "text": "דני משחק כדורגל כל יום שלישי"}]


def raw(*items: dict) -> str:
    return json.dumps({"suggestions": list(items)}, ensure_ascii=False)


class CleanTest(unittest.TestCase):
    def test_a_new_fact_passes_with_no_memory_id(self) -> None:
        out = mr.clean(raw({"op": "add", "text": "לדני יש בת בשם נועה, בת 6", "why": "סיפר על יום ההולדת", "id": 3}), BANK, [])
        self.assertEqual(out, [{"op": "add", "text": "לדני יש בת בשם נועה, בת 6", "why": "סיפר על יום ההולדת",
                                "memory_id": None}])

    def test_what_is_already_known_is_dropped(self) -> None:
        out = mr.clean(raw({"op": "add", "text": "דני שותה קפה שחור, בלי סוכר", "why": ""},           # in the bank
                           {"op": "add", "text": "דני גר בחיפה", "why": ""},                          # in the profile
                           {"op": "add", "text": "דני צמחוני", "why": ""}),                           # suggested before
                       BANK, [{"text": "דני צמחוני", "state": "declined", "memory_id": None}],
                       about_user="קוראים לי דני. אני גר בחיפה.")
        self.assertEqual(out, [])

    def test_the_profile_counts_as_known_even_in_other_words(self) -> None:
        # measured: "דני גר בחיפה" came back from a profile that says "אני מפתח תוכנה וגר בחיפה"
        profile = "# about me\nקוראים לי דני. פני אליי בלשון זכר. אני מפתח תוכנה וגר בחיפה. אני אוהב תשובות קצרות."
        for text in ("דני גר בחיפה.", "המשתמש גר בחיפה", "דני מפתח תוכנה", "שם המשתמש: דני כהן"):
            self.assertEqual(mr.clean(raw({"op": "add", "id": None, "text": text, "why": ""}), [], [], profile), [], text)
        self.assertEqual(len(mr.clean(raw({"op": "add", "id": None, "text": "דני גר עם אשתו מיכל", "why": ""}), [], [], profile)), 1)

    def test_secrets_never_become_suggestions(self) -> None:
        for text in ("הסיסמה של הוויפי היא Dani2026", "הקוד של השער הוא 4590", "כרטיס האשראי של דני נגמר ב-1234",
                     "מספר החשבון 4580 1234 5678 9012"):
            self.assertEqual(mr.clean(raw({"op": "add", "text": text, "why": ""}), BANK, []), [], text)
        for text in ("דני כותב קוד פתוח מאז 2015", "קודם גר בתל אביב, משנת 2019"):  # not secrets
            self.assertEqual(len(mr.clean(raw({"op": "add", "text": text, "why": ""}), BANK, [])), 1, text)

    def test_update_and_delete_need_a_memory_that_exists(self) -> None:
        out = mr.clean(raw({"op": "update", "id": 99, "text": "x y z", "why": ""},
                           {"op": "update", "id": 7, "text": "דני משחק כדורגל כל יום שלישי", "why": ""},  # no change
                           {"op": "delete", "id": 7, "text": "whatever the model wrote", "why": "הפסיק"},
                           {"op": "update", "id": 3, "text": "דני עבר לתה ירוק, הפסיק לשתות קפה", "why": ""}),
                       BANK, [])
        self.assertEqual([(s["op"], s["memory_id"], s["text"]) for s in out],
                         [("delete", 7, BANK[1]["text"]), ("update", 3, "דני עבר לתה ירוק, הפסיק לשתות קפה")])

    def test_only_what_the_user_talked_about(self) -> None:
        # measured on smart: a conversation about a new job came back with "delete: his daughter is Noa"
        bank = [{"id": 4, "text": "דני עובד כמפתח תוכנה בסטארטאפ"}, {"id": 6, "text": "לדני יש בת בשם נועה"}]
        said = "עזבתי את הסטארטאפ. ביום ראשון אני מתחיל בבנק, כמנהל פרויקטים"
        out = mr.clean(raw({"op": "update", "id": 4, "text": "דני מעביר 5000 שקל בחודש לוועד", "why": ""},  # not said
                           {"op": "update", "id": 4, "text": "דני עובד כמנהל פרויקטים בבנק", "why": ""},
                           {"op": "delete", "id": 6, "text": "", "why": ""},
                           {"op": "add", "id": None, "text": "דני מעביר 5000 שקל בחודש לחשבון של הוועד", "why": ""}),
                       bank, [], "קוראים לי דני", said)
        self.assertEqual([(s["op"], s["memory_id"]) for s in out], [("update", 4)])

    def test_one_suggestion_per_memory_while_one_waits(self) -> None:
        pending = [{"text": "דני משחק כדורגל ביום רביעי", "state": "pending", "memory_id": 7}]
        out = mr.clean(raw({"op": "update", "id": 7, "text": "דני הפסיק לשחק כדורגל", "why": ""}), BANK, pending)
        self.assertEqual(out, [])

    def test_at_most_four_and_no_repeats_within_one_answer(self) -> None:
        many = [{"op": "add", "text": t, "why": ""} for t in ("דני אוהב שקשוקה", "דני רץ מרתון", "לדני יש אופנוע",
                                                             "דני מנגן בגיטרה", "דני לומד יפנית")]
        self.assertEqual(len(mr.clean(raw(*many), [], [])), 4)
        twice = mr.clean(raw({"op": "add", "text": "לדני יש חתולה בשם מיצי", "why": ""},
                             {"op": "add", "text": "לדני יש חתולה, מיצי", "why": ""}), [], [])
        self.assertEqual(len(twice), 1)

    def test_junk_answers_give_nothing(self) -> None:
        self.assertEqual(mr.clean("not json", BANK, []), [])
        self.assertEqual(mr.clean('{"suggestions": "none"}', BANK, []), [])
        self.assertEqual(mr.clean(raw({"op": "rename", "text": "x", "why": ""}), BANK, []), [])
        wrapped = 'Here you go: {"suggestions": [{"op": "add", "text": "דני אוהב שקשוקה", "why": ""}]}'
        self.assertEqual(len(mr.clean(wrapped, BANK, [])), 1)

    def test_the_task_lists_the_bank_and_what_was_offered(self) -> None:
        t = mr.task(BANK, [{"text": "דני צמחוני"}])
        self.assertIn("#7 דני משחק כדורגל", t)
        self.assertIn("- דני צמחוני", t)
        self.assertIn("(empty)", mr.task([], []))


class ReviewQueueTest(unittest.TestCase):
    def setUp(self) -> None:
        self.s = Store(":memory:")

    def conversation(self, *texts: str, age_s: float = 3600) -> str:
        c = self.s.create_conversation("t")
        for i, t in enumerate(texts):
            self.s.add_message(c["id"], "user" if i % 2 == 0 else "assistant", t)
        with self.s._db:
            self.s._db.execute("UPDATE messages SET created_at = created_at - ? WHERE conversation_id = ?", (age_s, c["id"]))
        return c["id"]

    def test_only_quiet_conversations_with_something_said(self) -> None:
        quiet = self.conversation("הבת שלי נועה חוגגת שש בשבוע הבא, רעיון למתנה?", "אולי ערכת יצירה")
        self.conversation("עוד שיחה שעוד לא נגמרה, מדברים עכשיו", "כן", age_s=0)
        short = self.conversation("היי", "שלום!")
        found = self.s.to_review(time.time() - 900, mr.MIN_USER_CHARS)
        self.assertEqual([c["id"] for c in found], [quiet])
        self.assertEqual(self.s.to_review(time.time() - 900, mr.MIN_USER_CHARS), [found[0]])  # not marked yet
        # the short one was marked on the way, so it isn't looked at again
        self.assertNotIn(short, [c["id"] for c in self.s.to_review(time.time() - 900, 0)])

    def test_reviewed_once_until_new_messages_arrive(self) -> None:
        conv = self.conversation("אני צמחוני כבר שנתיים, תני לי מתכון לערב", "מה דעתך על שקשוקה?")
        [c] = self.s.to_review(time.time() - 900)
        self.s.mark_reviewed(conv, c["last_at"])
        self.assertEqual(self.s.to_review(time.time() - 900), [])
        self.s.add_message(conv, "user", "ובעצם גם בלי ביצים, אני טבעוני עכשיו")
        with self.s._db:
            # a little later than the reviewed ones (time.time() on Windows can repeat within ~15 ms)
            self.s._db.execute("UPDATE messages SET created_at = created_at - 3500 WHERE content LIKE '%טבעוני%'")
        self.assertEqual([x["id"] for x in self.s.to_review(time.time() - 900)], [conv])

    def test_a_suggestion_shows_the_memory_as_it_is_now(self) -> None:
        m = self.s.add_memory("דני משחק כדורגל כל יום שלישי")
        s = self.s.add_suggestion(None, "update", "דני הפסיק לשחק כדורגל", "אמר שהברך כואבת", m["id"])
        self.assertEqual(s["memory_text"], "דני משחק כדורגל כל יום שלישי")
        self.assertTrue(self.s.decide_suggestion(s["id"], "declined"))
        self.assertFalse(self.s.decide_suggestion(s["id"], "accepted"))  # decided once
        self.assertEqual(self.s.suggestions(), [])
        self.assertEqual(len(self.s.suggestions("")), 1)


class ReviewerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.s = Store(":memory:")
        c = self.s.create_conversation("t")
        self.s.add_message(c["id"], "user", "הבת שלי נועה חוגגת שש בשבוע הבא, רעיון למתנה?")
        with self.s._db:
            self.s._db.execute("UPDATE messages SET created_at = created_at - 3600")
        self.conv = c["id"]
        self.errors: list[str] = []

    def run_once(self, review, ready=lambda: True) -> tuple[int, mr.MemoryReviewer]:
        r = mr.MemoryReviewer(self.s, review, ready, self.errors.append)
        return asyncio.run(r.run_once()), r

    def test_nothing_runs_unless_bina_is_idle(self) -> None:
        async def review(conv: dict) -> int:
            raise AssertionError("must not run")
        self.assertEqual(self.run_once(review, ready=lambda: False)[0], 0)

    def test_a_failed_review_is_marked_done_but_a_lost_model_is_retried_later(self) -> None:
        async def broken(conv: dict) -> int:
            raise ValueError("the model wrote nonsense")
        self.run_once(broken)
        self.assertEqual(self.s.to_review(time.time()), [])  # not tried forever

        self.s.mark_reviewed(self.conv, 0)
        async def gone(conv: dict) -> int:
            raise httpx.ConnectError("llama-server is down")
        _, reviewer = self.run_once(gone)
        self.assertEqual(len(self.s.to_review(time.time())), 1)  # still waiting
        self.assertGreater(reviewer._paused_until, time.time())
        self.assertIn("will retry", self.errors[-1])

    def test_a_request_the_server_refuses_is_skipped_not_retried_forever(self) -> None:
        # a 400 (say, too long for the window) would otherwise block every later conversation
        async def too_long(conv: dict) -> int:
            raise mr.ServerError(400, "the request exceeds the available context size")
        _, reviewer = self.run_once(too_long)
        self.assertEqual(self.s.to_review(time.time()), [])
        self.assertEqual(reviewer._paused_until, 0.0)

    def test_the_user_coming_back_interrupts_a_review(self) -> None:
        async def main() -> None:
            started = asyncio.Event()

            async def slow(conv: dict) -> int:
                started.set()
                await asyncio.sleep(30)
                return 1

            r = mr.MemoryReviewer(self.s, slow, lambda: True, self.errors.append)
            run = asyncio.create_task(r.run_once())
            await started.wait()
            r.interrupt()
            self.assertEqual(await asyncio.wait_for(run, 2), 0)
        asyncio.run(main())
        self.assertEqual(len(self.s.to_review(time.time())), 1)  # left for later


class SuggestionsApiTest(ServerBase):
    def test_a_quiet_conversation_becomes_suggestions_and_accepting_writes_the_bank(self) -> None:
        old = self.store.add_memory("דני משחק כדורגל כל יום שלישי")
        conv = self.store.create_conversation("t")
        self.store.add_message(conv["id"], "user", "הבת שלי נועה חוגגת שש, ואת הכדורגל של שלישי הפסקתי")
        self.store.add_message(conv["id"], "assistant", "מזל טוב לנועה!")
        with self.store._db:
            self.store._db.execute("UPDATE messages SET created_at = created_at - 3600")
        sent: list[list[dict]] = []

        async def fake_ask(base_url: str, messages: list[dict], tools) -> tuple[str, dict]:
            sent.append(messages)
            return raw({"op": "add", "text": "לדני יש בת בשם נועה", "why": "סיפר על יום ההולדת"},
                       {"op": "delete", "id": old["id"], "text": "", "why": "הפסיק"},
                       {"op": "add", "text": "הסיסמה שלו 1234", "why": ""}), {"prompt_tokens": 40, "cached_tokens": 3000}

        ws = self.connect()
        with mock.patch.object(mr, "ask", fake_ask):
            made = self.client.portal.call(self.app.state.reviewer.run_once)
        self.assertEqual(made, 2)  # the password never made it
        self.assertEqual(self.until(ws, "memory.suggestions")[0]["pending"], 2)
        ws.__exit__(None, None, None)
        # the conversation itself, as chat sends it, then the app's message
        self.assertEqual(sent[0][0]["role"], "system")
        self.assertIn("הבת שלי נועה", sent[0][1]["content"])
        self.assertIn(f"#{old['id']} דני משחק כדורגל", sent[0][-1]["content"])

        pending = self.client.get("/api/memory-suggestions", headers=self.auth()).json()
        add, delete = pending
        self.assertEqual(delete["memory_text"], "דני משחק כדורגל כל יום שלישי")
        self.assertEqual(self.store.memories(), [old])  # nothing changed yet

        r = self.client.post(f"/api/memory-suggestions/{add['id']}", json={"accept": True, "text": "לדני יש בת, נועה (בת 6)"},
                             headers=self.auth())
        self.assertEqual(r.json(), {"pending": 1})
        self.client.post(f"/api/memory-suggestions/{delete['id']}", json={"accept": True}, headers=self.auth())
        self.assertEqual([m["text"] for m in self.store.memories()], ["לדני יש בת, נועה (בת 6)"])
        self.assertEqual(self.client.post(f"/api/memory-suggestions/{add['id']}", json={"accept": False},
                                          headers=self.auth()).status_code, 404)  # decided already
        # reviewed: no second round until something new is said
        with mock.patch.object(mr, "ask", fake_ask):
            self.assertEqual(self.client.portal.call(self.app.state.reviewer.run_once), 0)
        self.assertEqual(len(sent), 1)

    def test_declining_changes_nothing_and_a_vanished_memory_goes_stale(self) -> None:
        m = self.store.add_memory("דני גר ברמת גן")
        upd = self.store.add_suggestion(None, "update", "דני עבר לחיפה", "", m["id"])
        add = self.store.add_suggestion(None, "add", "דני אוהב שקשוקה", "")
        self.client.post(f"/api/memory-suggestions/{add['id']}", json={"accept": False}, headers=self.auth())
        self.assertEqual(len(self.store.memories()), 1)
        self.store.delete_memory(m["id"])
        r = self.client.post(f"/api/memory-suggestions/{upd['id']}", json={"accept": True}, headers=self.auth())
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.store.get_suggestion(upd["id"])["state"], "stale")

    def test_the_app_learns_the_count_when_it_connects(self) -> None:
        self.store.add_suggestion(None, "add", "דני אוהב שקשוקה", "")
        ws = self.client.websocket_connect("/ws")
        ws.__enter__()
        ws.send_json({"type": "hello", "token": self.token})
        ready = ws.receive_json()
        ws.__exit__(None, None, None)
        self.assertEqual(ready["memory_suggestions"], 1)

    def test_a_review_waits_while_the_user_is_around(self) -> None:
        conv = self.store.create_conversation("t")
        self.store.add_message(conv["id"], "user", "הבת שלי נועה חוגגת שש בשבוע הבא, רעיון למתנה?")
        with self.store._db:  # quiet for 20 minutes: long enough for the conversation...
            self.store._db.execute("UPDATE messages SET created_at = created_at - 1200")
        other = self.store.create_conversation("u")
        self.store.add_message(other["id"], "user", "רגע, עוד משהו")  # ...but the user just wrote elsewhere

        async def fake_ask(*a) -> tuple[str, dict]:
            raise AssertionError("must not run while the user is around")
        with mock.patch.object(mr, "ask", fake_ask):
            self.assertEqual(self.client.portal.call(self.app.state.reviewer.run_once), 0)


if __name__ == "__main__":
    unittest.main()
