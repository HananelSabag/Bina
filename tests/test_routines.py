"""Routines (26.11): richer repeat rules, "until I do it" reminders, done and snooze.

    cd tests && uv run python -m unittest test_routines -v
"""

import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from bina.store import Store
from bina.tools import ToolError
from bina.tools import reminders as rm

THU = datetime(2026, 11, 26, 9, 0)  # a Thursday


class RuleTest(unittest.TestCase):
    def nd(self, due: datetime, rule: str, after: datetime | None = None) -> datetime:
        return rm.next_due(due, rule, after or due)

    def test_workdays_skip_friday_and_saturday(self) -> None:
        self.assertEqual(self.nd(THU, "workdays"), datetime(2026, 11, 29, 9, 0))  # Thursday -> Sunday

    def test_certain_weekdays(self) -> None:
        sun = datetime(2026, 11, 29, 8, 0)
        self.assertEqual(self.nd(sun, "days:sun,wed"), datetime(2026, 12, 2, 8, 0))
        self.assertEqual(self.nd(datetime(2026, 12, 2, 8, 0), "days:sun,wed"), datetime(2026, 12, 6, 8, 0))

    def test_every_n_days_weeks_months(self) -> None:
        self.assertEqual(self.nd(THU, "daily/3"), datetime(2026, 11, 29, 9, 0))
        self.assertEqual(self.nd(THU, "weekly/2"), datetime(2026, 12, 10, 9, 0))
        self.assertEqual(self.nd(datetime(2026, 1, 31, 9), "monthly/3"), datetime(2026, 4, 30, 9))

    def test_hours_stay_inside_the_day(self) -> None:
        rule = "hours/2@08:00-22:00"
        self.assertEqual(self.nd(datetime(2026, 11, 26, 20, 0), rule), datetime(2026, 11, 26, 22, 0))
        self.assertEqual(self.nd(datetime(2026, 11, 26, 22, 0), rule), datetime(2026, 11, 27, 8, 0))

    def test_old_rules_still_work(self) -> None:
        self.assertEqual(self.nd(THU, "daily"), datetime(2026, 11, 27, 9, 0))
        self.assertEqual(self.nd(THU, "yearly"), datetime(2027, 11, 26, 9, 0))

    def test_first_time_lands_on_a_covered_day(self) -> None:
        self.assertEqual(rm.align_first(THU, "days:sun,wed"), datetime(2026, 11, 29, 9, 0))
        self.assertEqual(rm.align_first(datetime(2026, 11, 26, 6, 30), "hours/1@08:00-21:00"), datetime(2026, 11, 26, 8, 0))

    def test_labels(self) -> None:
        self.assertEqual(rm.repeat_label("workdays"), "בימי חול (א׳–ה׳)")
        self.assertEqual(rm.repeat_label("days:sun,wed"), "בימים א׳ ו-ד׳")
        self.assertEqual(rm.repeat_label("daily/2"), "כל יומיים")
        self.assertEqual(rm.repeat_label("hours/2@08:00-22:00"), "כל שעתיים, ⁦08:00–22:00⁩")

    def test_fields_to_rule(self) -> None:
        mk = lambda **k: rm.repeat_rule(rm.AddReminder(text="x", when="2026-12-01T08:00", **k))  # noqa: E731
        self.assertEqual(mk(repeat="days", days=["wed", "sun"]), "days:wed,sun")
        self.assertEqual(mk(repeat="days", days=["sun", "mon", "tue", "wed", "thu"]), "workdays")
        self.assertEqual(mk(repeat="hours", every=2), "hours/2@08:00-22:00")
        self.assertEqual(mk(repeat="daily", every=3), "daily/3")
        with self.assertRaises(ToolError):
            mk(repeat="days")

    def test_bad_rules_are_refused(self) -> None:
        for bad in ("hourly", "days:funday", "hours/0@08:00-22:00", "hours/2@22:00-08:00", "daily/0"):
            with self.assertRaises(ValueError, msg=bad):
                rm.parse_rule(bad)


class NagTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "bina.db")

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def fire(self, r: dict) -> dict:
        claimed = self.store.claim_due(r["id"], r["due_at"] + 1, None)
        assert claimed
        return claimed[0]

    def test_comes_back_until_done_then_stops(self) -> None:
        r = self.store.add_reminder("לקחת כדור", time.time() - 5, nag=15)
        fired = self.fire(r)
        follow = self.store.add_nag(fired, fired["fired_at"])
        self.assertEqual((follow["nag_of"], follow["state"]), (r["id"], "pending"))
        self.assertAlmostEqual(follow["due_at"], fired["fired_at"] + 15 * 60, delta=1)
        changed = {x["id"]: x["state"] for x in self.store.reminder_done(follow["id"])}
        self.assertEqual(changed, {r["id"]: "seen", follow["id"]: "cancelled"})

    def test_at_most_nag_times(self) -> None:
        r = self.fire(self.store.add_reminder("x", time.time() - 5, nag=5))
        count = 0
        while nxt := self.store.add_nag(r, time.time()):
            count += 1
            r = self.fire(nxt)
        self.assertEqual(count, Store.NAG_TIMES)

    def test_done_leaves_the_next_time_of_a_series(self) -> None:
        r = self.store.add_reminder("x", time.time() - 5, repeat="daily", nag=10)
        claimed = self.store.claim_due(r["id"], time.time(), time.time() + 86400)
        assert claimed
        done, nxt = claimed
        self.assertEqual(nxt["nag"], 10)  # the next day keeps "until I do it"
        self.store.reminder_done(done["id"])
        self.assertEqual(self.store.get_reminder(nxt["id"])["state"], "pending")

    def test_no_nag_for_messages_and_tasks(self) -> None:
        msg = self.store.add_reminder("x", time.time(), send_to="972500000000", compose="hi", nag=5)
        task = self.store.add_reminder("x", time.time(), task="do it", nag=5)
        self.assertIsNone(self.store.add_nag(msg, time.time()))
        self.assertIsNone(self.store.add_nag(task, time.time()))


if __name__ == "__main__":
    unittest.main()


import sys  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from test_core import ServerBase  # noqa: E402

from bina import config  # noqa: E402
from bina.tools import camera  # noqa: E402


class RoutineApiTest(ServerBase):
    def test_add_done_snooze(self) -> None:
        r = self.client.post("/api/reminders", headers=self.auth(), json={
            "text": "לשתות מים", "when": "2030-01-01T09:00", "repeat": "hours", "every": 2, "hours_between": "09:00-21:00"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["repeat"], "hours/2@09:00-21:00")
        fired = self.store.add_reminder("לקחת כדור", time.time() - 1, nag=15)
        self.store.claim_due(fired["id"], time.time(), None)
        later = self.client.post(f"/api/reminders/{fired['id']}/snooze", headers=self.auth(), json={"minutes": 10}).json()
        self.assertEqual((later["text"], later["nag"], later["state"]), ("לקחת כדור", 15, "pending"))
        self.assertEqual(self.store.get_reminder(fired["id"])["state"], "seen")
        done = self.client.post(f"/api/reminders/{later['id']}/done", headers=self.auth()).json()
        self.assertEqual(done["changed"], [])  # still upcoming: "done" isn't a cancel

    def test_bad_rule_is_a_400(self) -> None:
        r = self.client.post("/api/reminders", headers=self.auth(), json={"text": "x", "when": "2030-01-01T09:00", "repeat": "days"})
        self.assertEqual(r.status_code, 400)


class LiveViewTest(ServerBase):
    def setUp(self) -> None:
        super().setUp()
        config.save_secret(Path(self.tmp.name), "camera_code", camera.hash_code("1234"))
        self.played: list[bytes] = []
        played = self.played

        class FakeMic:  # never the real microphone or speakers in a test
            def __init__(self, want: str) -> None: ...
            def start(self) -> None: ...
            def take(self) -> list[bytes]: return [b"\x01\x00" * 8]
            def stop(self) -> None: ...

        class FakeSpeaker:
            def __init__(self, want: str) -> None: ...
            def play(self, pcm: bytes) -> None: played.append(pcm)
            def close(self) -> None: ...

        live = camera.LiveView(grab_source=lambda: b"\xff\xd8fake-jpeg\xff\xd9", mic=FakeMic, speaker=FakeSpeaker)
        live.MAX_S = 0.5
        self.app.state.live_view = live  # read by the endpoint on each request
        self.live = live

    @staticmethod
    def pieces(body: bytes) -> list[tuple[bytes, bytes]]:
        out = []
        while body:
            n = int.from_bytes(body[1:5], "big")
            out.append((body[:1], body[5:5 + n]))
            body = body[5 + n:]
        return out

    def start(self, **extra) -> list[tuple[bytes, bytes]]:
        from unittest.mock import patch
        with patch.object(camera, "tell_the_laptop", lambda what: None):
            r = self.client.post("/api/camera/live", headers=self.auth(), json={"code": "1234", **extra})
        self.assertEqual(r.status_code, 200, r.text)
        return self.pieces(r.content)

    def test_right_code_streams_frames(self) -> None:
        got = self.start()
        self.assertEqual(got[0][0], b"S")
        self.assertIn((b"V", b"\xff\xd8fake-jpeg\xff\xd9"), got)
        self.assertNotIn(b"A", {k for k, _ in got})  # no sound unless asked
        self.assertIsNone(self.live.viewer)  # the stream ended, the camera is free again

    def test_sound_comes_with_the_frames(self) -> None:
        self.assertIn((b"A", b"\x01\x00" * 8), self.start(sound=True))

    def test_talk_back_only_into_this_devices_viewing(self) -> None:
        me = self.client.get("/api/me", headers=self.auth()).json()
        self.live.session, self.live.viewer_id, self.live.viewer = "s1", me["id"], me["name"]
        with self.client.websocket_connect("/ws/live-talk") as ws:
            ws.send_json({"token": self.token, "session": "s1"})
            ws.send_bytes(b"\x02\x00" * 4)
            ws.send_bytes(b"\x03\x00" * 4)
            self.live.session = None  # the viewing ends: the talking ends with it
            with self.assertRaises(Exception):
                ws.receive_text()
        self.assertEqual(self.played, [b"\x02\x00" * 4, b"\x03\x00" * 4])
        self.live.session = "s2"
        with self.client.websocket_connect("/ws/live-talk") as ws:
            ws.send_json({"token": self.token, "session": "wrong"})
            with self.assertRaises(Exception):
                ws.receive_text()
        self.assertEqual(len(self.played), 2)

    def test_wrong_code_three_times_locks(self) -> None:
        for _ in range(3):
            r = self.client.post("/api/camera/live", headers=self.auth(), json={"code": "0000"})
            self.assertEqual(r.status_code, 403)
        r = self.client.post("/api/camera/live", headers=self.auth(), json={"code": "1234"})
        self.assertEqual(r.status_code, 403)
        self.assertIn("נעול", r.json()["detail"])

    def test_needs_the_device_token(self) -> None:
        self.assertEqual(self.client.post("/api/camera/live", json={"code": "1234"}).status_code, 401)
