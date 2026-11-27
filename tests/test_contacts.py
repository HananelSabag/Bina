from test_core import ServerBase


class ContactEditTest(ServerBase):
    def test_edit_keeps_the_id_and_does_not_redirect_scheduled_messages(self) -> None:
        created = self.client.post(
            "/api/contacts", json={"name": "Dana", "phone": "0541234567"}, headers=self.auth(),
        )
        self.assertEqual(created.status_code, 200)
        contact = created.json()[0]
        draft = self.store.add_reminder("Synthetic draft", 4_000_000_000, send_to=contact["phone"], compose="Hello")

        updated = self.client.patch(f"/api/contacts/{contact['id']}", json={
            "name": "Dana / Friend", "phone": "0547654321",
        }, headers=self.auth())

        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json(), [{**contact, "name": "Dana / Friend", "phone": "972547654321"}])
        self.assertEqual(self.store.get_reminder(draft["id"])["send_to"], contact["phone"])

    def test_rejects_unpaired_invalid_and_missing_contact_edits(self) -> None:
        valid = {"name": "Example", "phone": "+12025550125"}
        path = "/api/contacts/500"
        self.assertEqual(self.client.patch(path, json=valid).status_code, 401)
        self.assertEqual(self.client.patch(path, json=valid, headers=self.auth()).status_code, 404)
        self.assertEqual(self.client.patch(path, json={**valid, "name": "   "}, headers=self.auth()).status_code, 400)
        self.assertEqual(self.client.patch(path, json={**valid, "phone": "invalid"}, headers=self.auth()).status_code, 400)
