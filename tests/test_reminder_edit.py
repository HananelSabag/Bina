from datetime import datetime, timedelta

from test_core import ServerBase


class ReminderEditTest(ServerBase):
    def test_edit_in_place_keeps_the_series_and_propagates_its_new_anchor(self) -> None:
        now = datetime.now()
        next_year = now.year + 1
        original = self.store.add_reminder(
            "Synthetic anniversary", datetime(next_year, 1, 1, 9).timestamp(),
            repeat="yearly", duration=45,
        )
        r = self.client.patch(f"/api/reminders/{original['id']}", headers=self.auth(),
                              json={"text": "New title", "when": f"{next_year}-01-31T16:00"})
        self.assertEqual(r.status_code, 200, r.text)
        edited = r.json()
        due = datetime(next_year, 1, 31, 16).timestamp()
        self.assertEqual((edited["id"], edited["text"], edited["due_at"], edited["repeat"], edited["duration"]),
                         (original["id"], "New title", due, "yearly", 45))
        self.assertEqual((edited["revision"], edited["repeat_anchor"]), (1, due))
        following = datetime(next_year + 1, 1, 31, 16).timestamp()
        _, successor = self.store.claim_due(edited["id"], due + 1, following)
        self.assertEqual((successor["series"], successor["repeat_anchor"], successor["revision"]),
                         (edited["id"], due, 1))

    def test_edit_rejects_clock_and_preserves_item_on_invalid_input(self) -> None:
        due = (datetime.now() + timedelta(days=1)).timestamp()
        alarm = self.store.add_reminder("Synthetic alarm", due, alarm=True)
        ordinary = self.store.add_reminder("Synthetic reminder", due)
        r = self.client.patch(f"/api/reminders/{alarm['id']}", headers=self.auth(), json={"text": "Changed"})
        self.assertEqual(r.status_code, 409)
        path = f"/api/reminders/{ordinary['id']}"
        self.assertEqual(self.client.patch(path, json={"text": "Can't access"}).status_code, 401)
        self.assertEqual(self.client.patch(path, json={"text": "  "}, headers=self.auth()).status_code, 400)
        self.assertEqual(self.store.get_reminder(ordinary["id"])["text"], ordinary["text"])
