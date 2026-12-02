"""Runs kept by the core (runs.py, 2.12): a tool's run outlives the sheet it was started from, the card still comes
before anything that changes something, and a restart loses nothing quietly."""
import asyncio
import time
import unittest

from bina import direct, runs
from bina.store import Store
from bina.tools import Level, Result, ToolError, default_toolbox
from test_core import ServerBase


class RunsBase(ServerBase):
    def setUp(self) -> None:
        super().setUp()
        self.runs: runs.Runs = self.app.state.tool_runs

    def start(self, tool: str, text: str = "", status: int = 200, **more) -> dict:
        r = self.client.post("/api/runs", json={"tool": tool, "text": text, **more}, headers=self.auth())
        self.assertEqual(r.status_code, status, r.text)
        return r.json() if status == 200 else r.json()["detail"]

    def wait(self, run_id: str, *states: str) -> dict:
        for _ in range(200):
            r = self.client.get(f"/api/runs/{run_id}", headers=self.auth()).json()
            if r["state"] in (states or runs.FINISHED):
                return r
            time.sleep(0.02)
        self.fail(f"run stayed {r['state']}: {r}")

    def post(self, run_id: str, what: str, body: dict | None = None):
        return self.client.post(f"/api/runs/{run_id}/{what}", json=body or {}, headers=self.auth())

    def fills(self, args: dict, wait: float = 0) -> None:
        async def fill(base_url, t, text, stamp):
            await asyncio.sleep(wait)
            return args
        self.runs.deps.fill = fill

    @staticmethod
    def tomorrow() -> str:
        return time.strftime("%Y-%m-%dT09:00", time.localtime(time.time() + 86400))


class RunTest(RunsBase):
    def test_what_he_typed_runs_and_waits_for_him(self) -> None:
        ws = self.connect()
        r = self.start("add_note", "לקנות חלב")
        done = self.wait(r["id"])
        self.assertEqual((done["state"], done["seen"]), ("done", False))
        self.assertEqual(done["data"]["item"]["text"], "לקנות חלב")  # facts the app can open, edit and undo
        states = []
        while not states or states[-1] != "done":
            states.append(self.until(ws, "tool.run")[0]["run"]["state"])
        self.assertIn("running", states)
        self.assertEqual([x["id"] for x in self.runs.open()], [r["id"]])  # finished, not read yet
        self.assertTrue(self.post(r["id"], "seen").json()["seen"])
        self.assertEqual(self.runs.open(), [])
        self.assertEqual(self.client.get("/api/runs", headers=self.auth()).json()[0]["display"], done["display"])
        self.assertEqual(self.client.get("/api/runs").status_code, 401)
        ws.__exit__(None, None, None)

    def test_the_ready_event_carries_what_is_open(self) -> None:
        r = self.start("add_note", "משהו")
        self.wait(r["id"])
        with self.client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "hello", "token": self.token})
            ready = ws.receive_json()
        self.assertEqual([x["id"] for x in ready["runs"]], [r["id"]])
        self.assertNotIn("data", ready["runs"][0])  # the short form

    def test_a_model_filled_card_waits_for_his_ok_and_runs_exactly_that(self) -> None:
        self.fills({"text": "להתקשר לבנק", "when": self.tomorrow()})
        r = self.wait(self.start("add_reminder", "מחר ב-9 להתקשר לבנק")["id"], "confirm", "failed")
        self.assertEqual(r["state"], "confirm")
        self.assertIn("להתקשר לבנק", " ".join(r["card"]["lines"]))
        self.assertEqual(self.store.reminders("pending"), [])  # nothing saved yet
        self.post(r["id"], "confirm")
        done = self.wait(r["id"])
        self.assertEqual((done["state"], done["data"]["kind"]), ("done", "reminder"))
        self.assertEqual([x["id"] for x in self.store.reminders("pending")], [done["data"]["id"]])
        self.assertEqual(self.post(r["id"], "confirm").status_code, 422)  # once

    def test_no_means_nothing_runs(self) -> None:
        self.fills({"text": "להתקשר לבנק", "when": self.tomorrow()})
        r = self.wait(self.start("add_reminder", "מחר ב-9")["id"], "confirm")
        self.assertEqual(self.post(r["id"], "cancel").json()["state"], "cancelled")
        self.assertEqual(self.post(r["id"], "confirm").status_code, 422)
        self.assertEqual(self.store.reminders("pending"), [])
        self.assertEqual(self.runs.open(), [])  # his own no doesn't wait for him

    def test_a_card_that_changed_is_shown_again(self) -> None:
        contact = self.store.add_contact("דנה", "972501111111")
        self.fills({"to": "דנה", "idea": "בוקר טוב", "when": self.tomorrow()})
        r = self.wait(self.start("schedule_message", "מחר בוקר טוב לדנה")["id"], "confirm")
        self.store.edit_contact(contact["id"], "דנה", "972502222222")  # another number than the card showed
        again = self.post(r["id"], "confirm")
        self.assertEqual(again.status_code, 422)
        self.assertEqual(self.store.reminders("pending"), [])
        now = self.client.get(f"/api/runs/{r['id']}", headers=self.auth()).json()
        self.assertEqual(now["state"], "confirm")
        self.assertIn("2222", " ".join(now["card"]["lines"]))
        self.post(r["id"], "confirm")
        self.assertEqual(self.wait(r["id"])["state"], "done")

    def test_a_number_the_model_made_up_is_refused_in_hebrew(self) -> None:
        self.fills({"to": "0501234567", "idea": "בוקר טוב", "when": self.tomorrow()})
        r = self.wait(self.start("schedule_message", "תשלחי לדנה בוקר טוב")["id"])
        self.assertEqual((r["state"], r["fix"]), ("failed", "settings/contacts"))
        self.assertIn("המספר", r["error"])
        self.assertIn("number", r["detail"])

    def test_a_form_needs_no_model(self) -> None:
        self.manager.status.game_mode = True
        self.assertEqual(self.start("add_reminder", "מחר ב-9", status=422)["fix"], "form")
        self.assertEqual(self.start("make_page", "מחשבון", status=422)["fix"], "game")  # no form to fill in
        r = self.wait(self.start("add_reminder", "", args={"text": "לקחת כביסה", "when": self.tomorrow()})["id"])
        self.assertEqual(r["state"], "done")  # exactly what he filled in

    def test_a_dangerous_command_waits_and_a_blocked_one_never_runs(self) -> None:
        r = self.wait(self.start("run_command", "Remove-Item C:\\nothing-here-xyz")["id"], "confirm", "failed")
        self.assertEqual(r["state"], "confirm")
        self.assertTrue(r["card"]["danger"])
        self.post(r["id"], "cancel")
        blocked = self.wait(self.start("run_command", "diskpart")["id"])
        self.assertEqual(blocked["state"], "failed")
        self.assertIn("חסומה", blocked["error"])

    def test_the_camera_takes_the_code_with_the_live_views_lock(self) -> None:
        off = self.wait(self.start("camera_photo")["id"])
        self.assertEqual((off["state"], off["fix"]), ("failed", "settings/advanced"))
        self.client.put("/api/settings/camera-code", json={"code": "2468"}, headers=self.auth())
        r = self.wait(self.start("camera_photo")["id"], "confirm")
        self.assertTrue(r["card"]["needs_code"])
        self.assertEqual(self.post(r["id"], "confirm").status_code, 403)
        for _ in range(3):
            self.assertEqual(self.post(r["id"], "confirm", {"code": "0000"}).status_code, 403)
        # locked now: the right code doesn't open it either, and the camera was never touched
        self.assertEqual(self.post(r["id"], "confirm", {"code": "2468"}).status_code, 403)
        self.assertEqual(self.client.get(f"/api/runs/{r['id']}", headers=self.auth()).json()["state"], "confirm")

    def test_a_refusal_is_hebrew_and_leaves_no_run(self) -> None:
        self.assertIn("חסר", self.start("weather", "", status=422)["message"])
        self.assertIn("ארוך", self.start("remember", "א" * 1001, status=422)["message"])
        self.assertIn("אין כלי", self.start("no_such", "", status=422)["message"])
        self.assertIn("אין כלי", self.start("read_file", "C:\\x.txt", status=422)["message"])  # only from a result
        self.app.state.toolbox.set_disabled({"weather"})
        self.assertEqual(self.start("weather", "תל אביב", status=422)["fix"], "on")
        self.assertEqual(self.runs.listing(), [])

    def test_a_tool_that_fails_says_so_in_hebrew_and_waits_for_him(self) -> None:
        self.assertEqual(self.wait(self.start("my_calendar")["id"])["fix"], "settings/phone")
        r = self.wait(self.start("email_search", "חשבונית")["id"])
        self.assertEqual((r["state"], r["seen"], r["fix"]), ("failed", False, "settings/connections"))
        self.assertTrue(any("֐" <= ch <= "׿" for ch in r["error"]))

    def test_a_run_in_progress_can_be_cancelled_while_it_is_being_filled(self) -> None:
        self.fills({"text": "x", "when": self.tomorrow()}, wait=30)
        r = self.start("add_reminder", "מחר ב-9")
        self.assertEqual(self.post(r["id"], "cancel").json()["state"], "cancelled")
        self.assertEqual(self.store.reminders("pending"), [])

    def test_game_mode_stops_what_the_model_was_filling(self) -> None:
        self.fills({"text": "x", "when": self.tomorrow()}, wait=30)
        r = self.start("add_reminder", "מחר ב-9")
        self.client.post("/api/game-mode", json={"on": True}, headers=self.auth())
        stopped = self.wait(r["id"])
        self.assertEqual((stopped["state"], stopped["fix"]), ("failed", "form"))

    def test_history_is_his_to_clear(self) -> None:
        a, b = self.start("add_note", "א"), self.start("add_note", "ב")
        self.wait(a["id"]), self.wait(b["id"])
        self.assertEqual(self.client.delete(f"/api/runs/{a['id']}", headers=self.auth()).status_code, 200)
        self.assertEqual([x["id"] for x in self.runs.listing()], [b["id"]])
        self.client.delete("/api/runs", headers=self.auth())
        self.assertEqual(self.runs.listing(), [])
        self.assertEqual(len(self.store.find_notes()), 2)  # the notes themselves stay

    def test_tools_off_or_not_set_up_say_so(self) -> None:
        self.app.state.toolbox.set_disabled({"weather"})
        old = self.client.get("/api/tools", headers=self.auth()).json()
        self.assertNotIn("weather", [x["name"] for x in old])  # an app from before 2.12
        rows = {x["name"]: x for x in self.client.get("/api/tools?all=1", headers=self.auth()).json()}
        self.assertTrue(rows["weather"]["off"])
        self.assertEqual(rows["email_search"]["setup"]["fix"], "settings/connections")
        self.assertEqual(rows["remember"]["max"], 1000)

    def test_a_note_can_be_edited(self) -> None:
        n = self.store.add_note("ישן")
        r = self.client.patch(f"/api/notes/{n['id']}", json={"text": "חדש", "title": "כותרת"}, headers=self.auth())
        self.assertEqual((r.json()["text"], r.json()["title"]), ("חדש", "כותרת"))
        self.assertEqual(self.client.patch(f"/api/notes/{n['id']}", json={"text": "  "}, headers=self.auth()).status_code, 422)
        self.assertEqual(self.client.patch("/api/notes/999", json={"text": "x"}, headers=self.auth()).status_code, 404)
        self.assertEqual(self.client.patch(f"/api/notes/{n['id']}", json={"text": "x"}).status_code, 401)

    def test_claude_answers_one_at_a_time_and_the_thread_is_the_runs(self) -> None:
        from bina.tools import claude

        seen, asked = [], claude.ask_direct

        async def ask(question, ctx, fresh):  # never the real Claude in a test: it spends the owner's quota
            seen.append(("in", question))
            await asyncio.sleep(0.05)
            seen.append(("out", question))
            return Result(f"תשובה ל{question}", "Claude ענה")
        claude.ask_direct = ask
        self.addCleanup(setattr, claude, "ask_direct", asked)
        a = self.start("ask_claude", "שאלה ראשונה", fresh=True)
        b = self.start("ask_claude", "שאלה שנייה")
        self.wait(a["id"]), self.wait(b["id"])
        self.assertEqual([x[0] for x in seen], ["in", "out", "in", "out"])
        thread = self.client.get("/api/runs?tool=ask_claude", headers=self.auth()).json()
        self.assertEqual([(x["text"], x["fresh"], x["out"]) for x in thread],
                         [("שאלה שנייה", False, "תשובה לשאלה שנייה"), ("שאלה ראשונה", True, "תשובה לשאלה ראשונה")])


class FakePush:
    enabled = True

    def __init__(self) -> None:
        self.sent: list[tuple[str, str, dict]] = []

    async def send(self, token, title, body, *, channel, tag="", data=None) -> str:
        self.sent.append((title, body, data or {}))
        return "sent"


class PushTest(RunsBase):
    def app_overrides(self) -> dict:
        self.push = FakePush()
        return {"pusher": self.push}

    def test_a_result_reaches_the_phone_only_when_its_device_is_not_looking(self) -> None:
        dev = self.store.list_devices()[0]["id"]
        self.store.set_push_token(dev, "tok")
        ws = self.connect()
        self.wait(self.start("add_note", "כשאני מסתכל")["id"])
        self.assertEqual(self.push.sent, [])
        ws.send_json({"type": "presence", "looking": False})
        ws.send_json({"type": "ping"})
        self.until(ws, "pong")
        other = self.connect(self.pair("the laptop"))  # another screen that looks doesn't count: he's not at it
        r = self.start("add_note", "כשלא")
        self.wait(r["id"])
        time.sleep(0.1)
        self.assertEqual([(t, d["tool_run"]) for t, _, d in self.push.sent], [("שמירת הערה: מוכן", r["id"])])
        self.assertNotIn("כשלא", self.push.sent[0][1])  # what he wrote doesn't go through Google
        other.__exit__(None, None, None)
        ws.__exit__(None, None, None)


class RestartTest(unittest.TestCase):
    def rows(self, *made: tuple[str, str]) -> tuple[Store, runs.Runs]:
        store = Store(":memory:")
        for i, (tool, state) in enumerate(made):
            store.add_tool_run(f"r{i}", tool, tool, "x", "dev")
            store.set_tool_run(f"r{i}", state=state)
        deps = runs.Deps(store=store, toolbox=default_toolbox(), broadcast=None, log=print, context=None, model=None,
                         model_state=lambda: "ready", check_code=None, away=None, interrupt=lambda: None)
        return store, runs.Runs(deps)

    def test_what_was_in_flight_is_said_to_have_stopped(self) -> None:
        store, _ = self.rows(("add_reminder", "preparing"), ("run_command", "running"), ("add_reminder", "confirm"),
                             ("weather", "running"))
        got = [store.get_tool_run(f"r{i}") for i in range(4)]
        self.assertEqual([r["state"] for r in got], ["failed", "failed", "confirm", "failed"])
        self.assertIn("ייתכן שהפעולה", got[1]["error"])  # a command that was running may have done its work
        self.assertNotIn("ייתכן", got[3]["error"])

    def test_a_card_is_dropped_after_a_day(self) -> None:
        store, r = self.rows(("add_reminder", "confirm"))
        self.assertEqual(len(r.open()), 1)
        store._db.execute("UPDATE tool_runs SET updated_at = updated_at - ?", (runs.CONFIRM_S + 60,))
        self.assertEqual(r.open(), [])
        self.assertEqual(store.get_tool_run("r0")["state"], "cancelled")

    def test_the_oldest_go_and_what_is_open_stays(self) -> None:
        store, _ = self.rows(*[("weather", "done")] * 5, ("add_reminder", "confirm"))
        store._db.execute("UPDATE tool_runs SET created_at = created_at - 100 + CAST(SUBSTR(id, 2) AS INTEGER)")
        store.prune_tool_runs(0, 2)
        self.assertEqual({r["id"] for r in store.tool_runs()}, {"r4", "r5"})
        store.prune_tool_runs(time.time() + 10, 2)
        self.assertEqual({r["id"] for r in store.tool_runs()}, {"r5"})


class ErrorsTest(unittest.TestCase):
    def test_what_a_tap_opens_only_reads(self) -> None:
        box = default_toolbox()
        for e in direct.FOLLOW_UPS:
            self.assertEqual(box.tools[e.name].level, Level.READ, e.name)
            self.assertNotIn(e.name, [x["name"] for x in direct.catalog(box)])

    def test_every_error_is_hebrew_for_him(self) -> None:
        t = default_toolbox().tools["weather"]
        self.assertEqual(direct.explain(ToolError("boom", "נפל", "retry"), t), ("נפל", "boom", "retry"))
        said, detail, fix = direct.explain(ToolError("boom"), t)
        self.assertEqual((said, detail, fix), ("מזג האוויר: לא הצליח.", "boom", "retry"))
        self.assertEqual(direct.explain(direct.DirectError("חסר")), ("חסר", "", ""))


if __name__ == "__main__":
    unittest.main()
