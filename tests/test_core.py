"""Tests for the core service: storage, prompt building, auth and a full chat turn over the WebSocket.

No GPU or weights: the model manager and the LLM stream are replaced by fakes.

    uv run python -m unittest discover -s tests -v
"""

import asyncio
import contextlib
import dataclasses
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from bina import chat, config, embed, models, security
from bina.manager import ModelStatus
from bina.server import create_app, issue_pairing_code
from bina.store import Store


class FakeManager:
    """Stands in for ModelManager: the model is always ready, nothing is launched."""

    def __init__(self, registry: models.Registry) -> None:
        self.registry = registry
        self.status = ModelStatus(state="ready", profile="smart")
        self.on_status = None
        self.ensured: list[str] = []

    async def ensure(self, profile: str) -> models.ModelProfile:
        self.ensured.append(profile)
        return self.registry.get(profile)

    async def set_game_mode(self, on: bool, resume_profile=None, detail: str = "game mode") -> None:
        self.status.game_mode = on
        self.status.detail = detail if on else None

    @property
    def loaded(self):
        return self.status.profile if self.status.state in ("ready", "loading") else None

    async def shutdown(self) -> None:
        pass


async def fake_llm(base_url: str, messages: list[dict], think: bool, tools=None):
    yield "progress", (0, 600)
    yield "progress", (600, 600)
    if think:
        yield "reasoning", "thinking about it"
    for piece in ["שלום", ", ", "אני בינה."]:
        yield "content", piece
    yield "stats", {"output_tokens": 3, "tokens_per_second": 99.0}


async def slow_llm(base_url: str, messages: list[dict], think: bool, tools=None):
    yield "content", "first part"
    await asyncio.sleep(30)
    yield "content", "never sent"


class StoreTest(unittest.TestCase):
    def test_conversation_roundtrip_and_cascade_delete(self) -> None:
        s = Store(":memory:")
        c = s.create_conversation("hello")
        s.add_message(c["id"], "user", "hi")
        s.add_message(c["id"], "assistant", "שלום", meta={"tokens_per_second": 18.2})
        msgs = s.messages(c["id"])
        self.assertEqual([m["role"] for m in msgs], ["user", "assistant"])
        self.assertEqual(msgs[1]["meta"]["tokens_per_second"], 18.2)
        self.assertEqual(s.list_conversations()[0]["preview"], "שלום")
        self.assertTrue(s.delete_conversation(c["id"]))
        self.assertEqual(s.messages(c["id"]), [])


class StoreThreadsTest(unittest.TestCase):
    def test_lookups_stay_correct_while_other_threads_write(self) -> None:
        # Regression: auth ran in a thread pool and a lookup during a write returned nothing,
        # which logged a valid device out.
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            s = Store(Path(tmp) / "t.db")
            dev = s.add_device("phone", security.hash_secret("tok"), "127.0.0.1")
            misses: list[int] = []

            def hammer() -> None:
                for _ in range(200):
                    if not s.device_by_token_hash(security.hash_secret("tok")):
                        misses.append(1)
                    s.touch_device(dev["id"], "127.0.0.1")

            threads = [threading.Thread(target=hammer) for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            s.close()
        self.assertEqual(misses, [])


class PromptTest(unittest.TestCase):
    def test_the_users_profile_goes_into_the_system_prompt(self) -> None:
        self.assertNotIn("About the user", chat.system_prompt(""))
        self.assertIn("Address me as male", chat.system_prompt("Address me as male"))

    def test_system_prompt_first_and_history_trimmed_from_the_oldest(self) -> None:
        history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"{i} " + "x" * 4000}
                   for i in range(40)]
        prompt = chat.build_prompt(history, ctx_tokens=8192)
        self.assertEqual(prompt[0], {"role": "system", "content": chat.SYSTEM_PROMPT})
        self.assertTrue(prompt[-1]["content"].startswith("39 "))  # the newest message always stays
        self.assertLess(len(prompt), 41)

    def test_answers_stopped_before_a_word_are_left_out_of_the_history(self) -> None:
        history = [{"role": "user", "content": "a"}, {"role": "assistant", "content": ""},
                   {"role": "user", "content": "b"}, {"role": "assistant", "content": "ok"}, {"role": "user", "content": "c"}]
        prompt = chat.build_prompt(history, ctx_tokens=32768)
        self.assertEqual([m["content"] for m in prompt[1:]], ["a", "b", "ok", "c"])

    def test_title_is_one_short_line(self) -> None:
        self.assertEqual(chat.title_from("  שלום\n  עולם "), "שלום עולם")
        self.assertTrue(chat.title_from("א" * 100).endswith("…"))


def synthetic_png(path: Path, w: int = 3000, h: int = 2000) -> Path:
    """A made-up image (never a real photo) under a Hebrew folder name, like the inbox's."""
    import cv2
    import numpy as np

    path.parent.mkdir(parents=True, exist_ok=True)
    img = np.full((h, w, 3), 255, np.uint8)
    cv2.circle(img, (w // 3, h // 2), h // 5, (0, 0, 220), -1)
    cv2.imencode(".png", img)[1].tofile(str(path))
    return path


class VisionPromptTest(unittest.TestCase):
    """Images go to the model inside the message when it has vision, and as a note when it doesn't."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "בינה"
        chat._image_url.cache_clear()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def msg(self, name: str, text: str = "מה יש פה?") -> dict:
        p = synthetic_png(self.dir / name)
        return {"role": "user", "content": text, "created_at": time.time(),
                "meta": {"attachments": [{"name": name, "size": p.stat().st_size, "mime": "image/png", "path": str(p)}]}}

    def test_with_vision_the_image_is_in_the_message_shrunk(self) -> None:
        import base64

        import cv2
        import numpy as np

        prompt = chat.build_prompt([self.msg("a.png")], 32768, vision=True)
        text, image = prompt[-1]["content"]
        self.assertEqual(text["type"], "text")
        self.assertIn(chat.SEEN, text["text"])
        url = image["image_url"]["url"]
        self.assertTrue(url.startswith("data:image/jpeg;base64,"))
        img = cv2.imdecode(np.frombuffer(base64.b64decode(url.split(",", 1)[1]), np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(max(img.shape[:2]), chat.IMAGE_SIDE)  # 3000px → 1600, the aspect kept

    def test_without_vision_it_is_a_note_and_plain_text(self) -> None:
        prompt = chat.build_prompt([self.msg("a.png")], 32768)
        self.assertIsInstance(prompt[-1]["content"], str)
        self.assertIn(chat.UNSEEN, prompt[-1]["content"])

    def test_only_the_newest_images_are_shown(self) -> None:
        history = []
        for i in range(chat.MAX_IMAGES + 2):
            history += [self.msg(f"{i}.png"), {"role": "assistant", "content": "ok"}]
        prompt = chat.build_prompt(history, 32768, vision=True)
        users = [m for m in prompt if m["role"] == "user"]
        shown = [m for m in users if isinstance(m["content"], list)]
        self.assertEqual(len(shown), chat.MAX_IMAGES)
        self.assertIs(users[-1], shown[-1])  # the newest is always among them
        self.assertIn(chat.OLDER, users[0]["content"])

    def test_a_screenshot_result_is_shown_too(self) -> None:
        p = synthetic_png(self.dir / "screen.png", 2560, 1440)
        history = [{"role": "user", "content": "מה על המסך?"},
                   {"role": "assistant", "content": "", "meta": {"tool_calls": [{"id": "c1", "name": "take_screenshot", "arguments": "{}"}]}},
                   {"role": "tool", "content": "Screenshot taken.", "meta": {"tool_call_id": "c1", "file": {
                       "name": "screen.png", "size": 1, "mime": "image/png", "path": str(p)}}}]
        with_eyes = chat.build_prompt(history, 32768, vision=True)[-1]["content"]
        self.assertEqual([part["type"] for part in with_eyes], ["text", "image_url"])
        self.assertIn(chat.SEEN, with_eyes[0]["text"])
        self.assertIn(chat.UNSEEN, chat.build_prompt(history, 32768)[-1]["content"])

    def test_an_image_that_cant_be_opened_says_so(self) -> None:
        bad = self.dir / "photo.heic"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_bytes(b"not really an image")
        m = {"role": "user", "content": "", "meta": {"attachments": [
            {"name": "photo.heic", "size": 19, "mime": "image/heic", "path": str(bad)}]}}
        content = chat.build_prompt([m], 32768, vision=True)[-1]["content"]
        self.assertIsInstance(content, str)
        self.assertIn(chat.UNREADABLE, content)
        bad.unlink()  # deleted since: said plainly, not "a format you can't open"
        content = chat.build_prompt([m], 32768, vision=True)[-1]["content"]
        self.assertIn(chat.GONE, content)
        self.assertNotIn("it's saved", content)

    def test_the_call_log_keeps_a_placeholder_not_the_image(self) -> None:
        from bina.calllog import without_images

        prompt = chat.build_prompt([self.msg("a.png")], 32768, vision=True)
        logged = without_images(prompt)
        self.assertNotIn("base64", str(logged))
        self.assertIn("data URL", logged[-1]["content"][1]["image_url"]["url"])
        self.assertIn("base64", str(prompt))  # the prompt itself is untouched


class VisionModelTest(unittest.TestCase):
    def test_the_projector_is_passed_only_when_its_file_is_there(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "mmproj.gguf"
            m = models.ModelProfile(name="smart", path=Path(tmp) / "m.gguf", port=1, ctx=1, mmproj=proj)
            self.assertFalse(m.vision)
            self.assertEqual(m.vision_args(), ["--no-mmproj"])
            proj.write_bytes(b"GGUF")
            self.assertTrue(m.vision)
            self.assertEqual(m.vision_args()[:2], ["--mmproj", str(proj)])
            self.assertIn("--image-max-tokens", m.vision_args())


class ServerBase(unittest.TestCase):
    llm = staticmethod(fake_llm)

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        ui = Path(self.tmp.name) / "ui"
        (ui / "assets").mkdir(parents=True)
        (ui / "index.html").write_text("<!doctype html><title>t</title>", encoding="utf-8")
        registry = models.load()
        settings = dataclasses.replace(config.load(registry), data_dir=Path(self.tmp.name), autoload=False,
                                       **self.settings_overrides())
        self.manager = FakeManager(registry)
        self.store = Store(":memory:")
        # search by meaning points at an empty folder: a test never starts the real embedding model
        offline = embed.Semantic(self.store, embed.Embedder(Path(self.tmp.name) / "models", Path("none"), Path(self.tmp.name)))
        self.app = create_app(registry, settings, store=self.store, manager=self.manager, llm=self.llm,
                              ui_dist=ui, guard=security.Guard(), about_user="",
                              **{"semantic": offline, **self.app_overrides()})
        # never the real laptop camera in a test (26.11): the live view gets a source with no frames
        from bina.tools import camera
        self.app.state.live_view = camera.LiveView(grab_source=lambda: None, mic=object, speaker=object)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.token = self.pair("test device")

    def app_overrides(self) -> dict:
        return {}  # e.g. a fake push sender

    def settings_overrides(self) -> dict:
        # tests never look at, or save into, the real Documents folder; memory reviews run only when a test asks
        # the home network open, whatever bina.toml says: HomeNetworkOffTest closes it
        return {"file_roots": (), "inbox": Path(self.tmp.name) / "inbox", "memory_review": False, "home_network": True}

    def pair(self, name: str) -> str:
        code, _ = issue_pairing_code(self.store)
        r = self.client.post("/api/pair", json={"code": code, "name": name})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["token"]

    def tearDown(self) -> None:
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def auth(self) -> dict:
        return {"Authorization": f"Bearer {self.token}"}

    def connect(self, token: str | None = None):
        ws = self.client.websocket_connect("/ws")
        ws.__enter__()
        ws.send_json({"type": "hello", "token": token or self.token})
        self.assertEqual(ws.receive_json()["type"], "ready")
        return ws

    def until(self, ws, kind: str) -> tuple[dict, list[dict]]:
        seen = []
        while True:
            ev = ws.receive_json()
            seen.append(ev)
            if ev["type"] == kind:
                return ev, seen


class ServerTest(ServerBase):
    def test_rest_requires_the_token(self) -> None:
        self.assertEqual(self.client.get("/api/health").status_code, 200)  # the only open endpoint
        self.assertEqual(self.client.get("/api/conversations").status_code, 401)
        bad = {"Authorization": "Bearer nope"}
        self.assertEqual(self.client.get("/api/conversations", headers=bad).status_code, 401)
        self.assertEqual(self.client.get("/api/conversations", headers=self.auth()).status_code, 200)

    def test_websocket_rejects_a_wrong_token(self) -> None:
        with self.client.websocket_connect("/ws") as ws:
            ws.send_json({"type": "hello", "token": "nope"})
            with self.assertRaises(Exception):
                ws.receive_json()

    def test_a_full_chat_turn_is_streamed_and_stored(self) -> None:
        ws = self.connect()
        ws.send_json({"type": "chat.send", "text": "היי בינה", "think": True})
        end, seen = self.until(ws, "turn.end")
        ws.__exit__(None, None, None)

        kinds = [e["type"] for e in seen]
        self.assertEqual(kinds[:2], ["conversation", "turn.start"])
        progress = [(e["done"], e["total"]) for e in seen if e["type"] == "turn.progress"]
        self.assertEqual(progress, [(0, 600), (600, 600)])  # reading the prompt, before any delta
        self.assertLess(kinds.index("turn.progress"), kinds.index("delta"))
        self.assertIn("think_s", end["message"]["meta"])  # how long the reasoning took
        deltas = [e for e in seen if e["type"] == "delta"]
        self.assertEqual(deltas[0]["channel"], "reasoning")
        self.assertEqual("".join(d["text"] for d in deltas if d["channel"] == "content"), "שלום, אני בינה.")
        self.assertEqual(end["message"]["meta"]["tokens_per_second"], 99.0)
        self.assertFalse(end["stopped"])

        conv_id = end["conversation_id"]
        conv = self.client.get(f"/api/conversations/{conv_id}", headers=self.auth()).json()
        self.assertEqual([m["role"] for m in conv["messages"]], ["user", "assistant"])
        self.assertEqual(conv["title"], "היי בינה")
        self.assertEqual(self.manager.ensured, ["smart"])

    def test_a_new_conversation_carries_the_senders_ref(self) -> None:
        ws = self.connect()
        ws.send_json({"type": "chat.send", "text": "hi", "client_ref": "abc123"})
        conv, _ = self.until(ws, "conversation")
        self.until(ws, "turn.end")
        ws.__exit__(None, None, None)
        self.assertEqual(conv["client_ref"], "abc123")

    def test_chat_messages_are_rate_limited_per_device(self) -> None:
        self.app.state.guard.messages = security.SlidingWindow(limit=2, window_s=60)
        ws = self.connect()
        for _ in range(2):
            ws.send_json({"type": "chat.send", "text": "hi"})
            self.until(ws, "turn.end")
        ws.send_json({"type": "chat.send", "text": "one too many"})
        err, _ = self.until(ws, "error")
        ws.__exit__(None, None, None)
        self.assertIn("slow down", err["message"])

    def test_game_mode_survives_a_restart(self) -> None:
        self.client.post("/api/game-mode", json={"on": True}, headers=self.auth())
        self.assertTrue((Path(self.tmp.name) / "game_mode").exists())
        # a core that starts again (a crash, the logon task) comes back in game mode, model unloaded
        registry = models.load()
        settings = dataclasses.replace(config.load(registry), data_dir=Path(self.tmp.name), autoload=True,
                                       **self.settings_overrides())
        manager = FakeManager(registry)
        manager.status.game_mode = False
        app = create_app(registry, settings, store=Store(":memory:"), manager=manager, llm=self.llm,
                         ui_dist=Path(self.tmp.name) / "ui", guard=security.Guard(), about_user="")
        with TestClient(app):
            self.assertTrue(manager.status.game_mode)
            self.assertEqual(manager.ensured, [])  # nothing was loaded onto the GPU
        self.client.post("/api/game-mode", json={"on": False}, headers=self.auth())
        self.assertFalse((Path(self.tmp.name) / "game_mode").exists())

    def test_unknown_profile_is_an_error_event_not_a_crash(self) -> None:
        ws = self.connect()
        ws.send_json({"type": "chat.send", "text": "hi", "profile": "no-such"})
        ev, _ = self.until(ws, "error")
        self.assertIn("unknown model profile", ev["message"])
        ws.send_json({"type": "ping"})
        self.assertEqual(ws.receive_json()["type"], "pong")  # the connection survived
        ws.__exit__(None, None, None)


class SecurityTest(ServerBase):
    def test_a_pairing_code_works_once(self) -> None:
        code, _ = issue_pairing_code(self.store)
        self.assertEqual(self.client.post("/api/pair", json={"code": code, "name": "a"}).status_code, 200)
        self.assertEqual(self.client.post("/api/pair", json={"code": code, "name": "b"}).status_code, 401)

    def test_codes_are_forgiving_about_case_and_dashes(self) -> None:
        code, _ = issue_pairing_code(self.store)
        typed = f"{code[:5].lower()}-{code[5:]}"
        self.assertEqual(self.client.post("/api/pair", json={"code": typed, "name": "a"}).status_code, 200)

    def test_an_expired_code_is_refused(self) -> None:
        self.store.add_pairing_code(security.hash_secret("OLDCODE123"), expires_at=time.time() - 1)
        self.assertEqual(self.client.post("/api/pair", json={"code": "OLDCODE123", "name": "a"}).status_code, 401)

    def test_tokens_are_stored_hashed(self) -> None:
        rows = [r[0] for r in self.store._db.execute("SELECT token_hash FROM devices").fetchall()]
        self.assertNotIn(self.token, rows)
        self.assertIn(security.hash_secret(self.token), rows)

    def test_removing_a_device_cuts_it_off_and_keeps_the_others(self) -> None:
        phone = self.pair("phone")
        ws = self.connect(phone)
        phone_id = self.client.get("/api/me", headers={"Authorization": f"Bearer {phone}"}).json()["id"]
        self.assertEqual(self.client.delete(f"/api/devices/{phone_id}", headers=self.auth()).status_code, 200)
        with self.assertRaises(Exception):  # its open socket was closed
            ws.receive_json()
        with contextlib.suppress(Exception):
            ws.__exit__(None, None, None)
        self.assertEqual(self.client.get("/api/status", headers={"Authorization": f"Bearer {phone}"}).status_code, 401)
        self.assertEqual(self.client.get("/api/status", headers=self.auth()).status_code, 200)

    def test_repeated_failures_lock_the_address_out(self) -> None:
        for _ in range(8):
            self.client.post("/api/pair", json={"code": "WRONGWRONG", "name": "x"})
        code, _ = issue_pairing_code(self.store)  # even a correct code is refused now
        self.assertEqual(self.client.post("/api/pair", json={"code": code, "name": "x"}).status_code, 429)
        self.assertEqual(self.client.get("/api/status", headers=self.auth()).status_code, 429)

    def test_the_internet_is_refused_even_in_lan_mode(self) -> None:
        outside = TestClient(self.app, client=("8.8.8.8", 4444))
        self.assertEqual(outside.get("/api/health").status_code, 403)
        home = TestClient(self.app, client=("192.168.1.50", 4444))
        self.assertEqual(home.get("/api/health").status_code, 200)
        tailscale = TestClient(self.app, client=("100.101.102.103", 4444))
        self.assertEqual(tailscale.get("/api/health").status_code, 200)

    def test_the_laptop_itself_is_never_locked_out(self) -> None:
        local = TestClient(self.app, client=("127.0.0.1", 4444))
        for _ in range(20):
            local.get("/api/status", headers={"Authorization": "Bearer wrong"})
        self.assertEqual(local.get("/api/status", headers=self.auth()).status_code, 200)

    def test_the_computer_itself_connects_without_a_code_and_nothing_else_does(self) -> None:
        """20.11: the code screen on the laptop sent the user to "Devices", which it couldn't open."""
        local = TestClient(self.app, client=("127.0.0.1", 4444), base_url="http://127.0.0.1:8420")
        here = {"Origin": "http://127.0.0.1:8420"}
        r = local.post("/api/pair/this-computer", json={"name": "Windows · Chrome · המחשב הזה"}, headers=here)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(local.get("/api/me", headers={"Authorization": f"Bearer {r.json()['token']}"}).json()["name"],
                         "Windows · Chrome · המחשב הזה")
        # another site open in a browser on this computer (its Origin), a DNS-rebound name (its Host),
        # a request with no Origin (not a browser page), and any other machine: all refused
        self.assertEqual(local.post("/api/pair/this-computer", json={}, headers={"Origin": "https://evil.example"}).status_code, 403)
        rebound = TestClient(self.app, client=("127.0.0.1", 4444), base_url="http://evil.example:8420")
        self.assertEqual(rebound.post("/api/pair/this-computer", json={}, headers={"Origin": "http://evil.example:8420"}).status_code, 403)
        self.assertEqual(local.post("/api/pair/this-computer", json={}).status_code, 403)
        phone = TestClient(self.app, client=("192.168.1.50", 4444), base_url="http://127.0.0.1:8420")
        self.assertEqual(phone.post("/api/pair/this-computer", json={}, headers=here).status_code, 403)

    def test_pages_get_a_strict_content_security_policy(self) -> None:
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("script-src 'self'", r.headers["content-security-policy"])
        self.assertIn("frame-ancestors 'none'", r.headers["content-security-policy"])
        self.assertEqual(r.headers["x-frame-options"], "DENY")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")

    def test_no_api_docs_are_exposed(self) -> None:
        self.assertNotIn("openapi", self.client.get("/openapi.json").text)


class HomeNetworkOffTest(ServerBase):
    """bina.toml `home_network = false` (20.11): the Wi-Fi gets nothing, not even "Bina is here"."""

    def settings_overrides(self) -> dict:
        return {**super().settings_overrides(), "home_network": False}

    def test_only_this_computer_and_tailscale_get_in(self) -> None:
        wifi = TestClient(self.app, client=("192.168.1.50", 4444))
        for path in ("/api/health", "/", "/api/status"):
            self.assertEqual(wifi.get(path).status_code, 403, path)
        with self.assertRaises(WebSocketDisconnect), wifi.websocket_connect("/ws") as ws:
            ws.receive_json()
        phone = TestClient(self.app, client=("100.101.102.103", 4444))
        self.assertEqual(phone.get("/api/health").status_code, 200)
        self.assertEqual(phone.get("/api/status", headers=self.auth()).status_code, 200)
        laptop = TestClient(self.app, client=("127.0.0.1", 4444))
        self.assertEqual(laptop.get("/api/health").status_code, 200)
        self.assertEqual(TestClient(self.app, client=("8.8.8.8", 4444)).get("/api/health").status_code, 403)
        # a new device is told to pair over Tailscale
        self.assertIs(self.client.post("/api/pairing", headers=self.auth()).json()["home_network"], False)


class StopTest(ServerBase):
    """The model hangs after its first words, so "stop" has something to cut."""

    llm = staticmethod(slow_llm)

    def test_stop_keeps_the_partial_answer(self) -> None:
        ws = self.connect()
        ws.send_json({"type": "chat.send", "text": "slow please"})
        _, _ = self.until(ws, "delta")  # the first words arrived; now the model "hangs"
        start_conv = self.client.get("/api/conversations", headers=self.auth()).json()[0]["id"]
        ws.send_json({"type": "chat.stop", "conversation_id": start_conv})
        end, _ = self.until(ws, "turn.end")
        ws.__exit__(None, None, None)
        self.assertTrue(end["stopped"])
        self.assertEqual(end["message"]["content"], "first part")

    def test_a_running_answer_is_visible_to_a_device_that_opens_it_late(self) -> None:
        ws = self.connect()
        ws.send_json({"type": "chat.send", "text": "slow please"})
        start, _ = self.until(ws, "turn.start")
        self.until(ws, "delta")
        conv = self.client.get(f"/api/conversations/{start['conversation_id']}", headers=self.auth()).json()
        self.assertTrue(conv["running"])
        self.assertEqual(conv["draft"]["content"], "first part")
        ws.send_json({"type": "chat.stop", "conversation_id": start["conversation_id"]})
        self.until(ws, "turn.end")
        ws.__exit__(None, None, None)

    def test_switching_models_mid_answer_is_refused(self) -> None:
        ws = self.connect()
        ws.send_json({"type": "chat.send", "text": "slow please"})
        start, _ = self.until(ws, "delta")
        r = self.client.post("/api/models/fast/load", headers=self.auth())
        self.assertEqual(r.status_code, 409)
        ws.send_json({"type": "chat.stop", "conversation_id": start["conversation_id"]})
        self.until(ws, "turn.end")
        ws.__exit__(None, None, None)


class ProtocolSyncTest(unittest.TestCase):
    """The UI's protocol.ts must know every event type the core sends or accepts."""

    def test_every_event_type_is_declared_in_the_ui(self) -> None:
        import re

        root = models.REPO_ROOT
        py = "".join((root / "core" / "bina" / f).read_text(encoding="utf-8")
                     for f in ("server.py", "chat.py", "agent.py", "tools/reminders.py"))
        sent = set(re.findall(r'"type": "([\w.]+)"', py)) | set(re.findall(r'\{"type":"([\w.]+)"', py))
        # the OpenAI shapes chat.py sends to llama-server (a tool call, an image's content parts), not events
        sent -= {"function", "text", "image_url"}
        accepted = set(re.findall(r'kind == "([\w.]+)"', py)) | {"hello"}
        ts = set(re.findall(r"type: '([\w.]+)'", (root / "ui" / "src" / "protocol.ts").read_text(encoding="utf-8")))
        self.assertTrue(sent, "found no event types in the core: the regex is out of date")
        self.assertEqual((sent | accepted) - ts, set())


class DesktopApiTest(ServerBase):
    """The desktop's "today" column and Ctrl+K."""

    def test_search_finds_titles_messages_and_memories(self) -> None:
        conv = self.store.create_conversation("תכנון סוף השבוע")
        self.store.add_message(conv["id"], "user", "תזכירי לי לקנות פרחים לשבת")
        self.store.add_memory("דני אוהב פרחים צהובים")
        r = self.client.get("/api/search", params={"q": "פרחים"}, headers=self.auth()).json()
        self.assertEqual([m["conversation_id"] for m in r["messages"]], [conv["id"]])
        self.assertEqual(len(r["memories"]), 1)
        self.assertEqual(self.client.get("/api/search", params={"q": "סוף השבוע"}, headers=self.auth()).json()
                         ["conversations"][0]["id"], conv["id"])
        self.assertEqual(self.client.get("/api/search", params={"q": "  "}, headers=self.auth()).json()["messages"], [])
        self.assertEqual(self.client.get("/api/search", params={"q": "x"}).status_code, 401)

    def test_system_says_who_is_connected(self) -> None:
        ws = self.connect()
        r = self.client.get("/api/system", headers=self.auth()).json()
        ws.__exit__(None, None, None)
        self.assertEqual(r["online"], ["test device"])
        self.assertIn("state", r["model"])


class AgendaApiTest(ServerBase):
    """Settings → reminders and notes: the user cancels and deletes directly, no approval card."""

    def test_cancelling_a_reminder_tells_every_device(self) -> None:
        r = self.store.add_reminder("לקנות חלב", time.time() + 3600)
        ws = self.connect()
        self.assertEqual(self.client.delete(f"/api/reminders/{r['id']}", headers=self.auth()).json()["state"], "cancelled")
        ev, _ = self.until(ws, "reminder")
        ws.__exit__(None, None, None)
        self.assertEqual((ev["reminder"]["id"], ev["reminder"]["state"]), (r["id"], "cancelled"))
        self.assertEqual(self.client.delete(f"/api/reminders/{r['id']}", headers=self.auth()).status_code, 404)  # once

    def test_a_tool_runs_straight_from_the_app(self) -> None:
        """30.11: list, prepare, run; no conversation, and the camera never runs without the personal code."""
        names = [x["name"] for x in self.client.get("/api/tools", headers=self.auth()).json()]
        self.assertIn("add_note", names)
        self.assertIn("ask_claude", names)
        prep = self.client.post("/api/tools/add_note/prepare", json={"text": "לקנות חלב"}, headers=self.auth()).json()
        self.assertEqual(prep["args"]["text"], "לקנות חלב")
        self.assertFalse(prep["confirm"])  # what he typed is exactly what runs
        out = self.client.post("/api/tools/add_note/run", json={"args": prep["args"]}, headers=self.auth())
        self.assertEqual(out.status_code, 200)
        self.assertIn("לקנות חלב", [n["text"] for n in self.store.find_notes()])
        self.assertEqual(self.client.post("/api/tools/no_such/run", json={}, headers=self.auth()).status_code, 422)
        self.assertEqual(self.client.post("/api/tools/weather/run", json={"args": {}}, headers=self.auth()).status_code, 422)
        # no personal code yet: the camera is off; with one, the card asks for it, and a wrong one never reaches it
        self.assertEqual(self.client.post("/api/tools/camera_photo/prepare", json={}, headers=self.auth()).status_code, 422)
        self.assertEqual(self.client.put("/api/settings/camera-code", json={"code": "2468"}, headers=self.auth()).status_code, 200)
        cam = self.client.post("/api/tools/camera_photo/prepare", json={}, headers=self.auth()).json()
        self.assertTrue(cam["confirm"] and cam["card"]["needs_code"])
        self.assertEqual(self.client.post("/api/tools/camera_photo/run", json={"args": {}, "code": "0000"},
                                          headers=self.auth()).status_code, 403)
        # 2.12: a number the model made up is refused at run; the one he typed goes through (the rule of 21.11)
        soon = time.strftime("%Y-%m-%dT08:00", time.localtime(time.time() + 3 * 86400))
        msg = {"to": "0501234567", "idea": "בוקר טוב", "when": soon}
        refused = self.client.post("/api/tools/schedule_message/run", json={"args": msg, "text": "תשלחי לדנה בוקר טוב"},
                                   headers=self.auth())
        self.assertEqual(refused.status_code, 422)
        self.assertIn("המספר", refused.json()["detail"])  # refused for the number, not for something else
        typed = self.client.post("/api/tools/schedule_message/run", json={"args": msg, "text": "בוקר טוב ל-050-1234567"},
                                 headers=self.auth())
        self.assertEqual(typed.status_code, 200, typed.text)
        self.assertEqual(self.client.get("/api/tools").status_code, 401)

    def test_notes_are_listed_and_deleted(self) -> None:
        n = self.store.add_note("הקוד של השער 4590", "שער")
        self.assertEqual([x["id"] for x in self.client.get("/api/notes", headers=self.auth()).json()], [n["id"]])
        self.client.delete(f"/api/notes/{n['id']}", headers=self.auth())
        self.assertEqual(self.client.get("/api/notes", headers=self.auth()).json(), [])
        self.assertEqual(self.client.get("/api/notes").status_code, 401)

    def test_the_phone_shares_its_calendar_and_can_take_it_back(self) -> None:
        event = {"title": "פגישה", "start": "2026-11-24T10:00", "end": "2026-11-24T11:00", "all_day": False,
                 "location": "", "calendar": "Personal"}
        r = self.client.post("/api/calendar", json={"calendar": "Personal", "events": [event]}, headers=self.auth())
        self.assertEqual(r.json(), {"ok": True, "events": 1})
        self.assertEqual(self.store.phone_calendar()["events"][0]["title"], "פגישה")
        bad = {**event, "start": "tomorrow"}
        self.assertEqual(self.client.post("/api/calendar", json={"events": [bad]}, headers=self.auth()).status_code, 422)
        self.assertEqual(self.client.post("/api/calendar", json={"events": []}).status_code, 401)
        self.client.delete("/api/calendar", headers=self.auth())
        self.assertIsNone(self.store.phone_calendar())

    def test_calendar_day_hides_binas_copies_and_includes_overlapping_events(self) -> None:
        path = "/api/calendar?day=2026-11-24"
        self.assertEqual(self.client.get(path).status_code, 401)
        self.assertEqual(self.client.get(path, headers=self.auth()).json(), {"synced_at": None, "events": []})
        events = [
            {"title": "External copy with the same name", "start": "2026-11-24T11:00"},
            {"title": "External copy with the same name", "start": "2026-11-24T11:00", "from_bina": True},
            {"title": "Continues today", "start": "2026-11-23T23:00", "end": "2026-11-24T01:00"},
            {"title": "Ends before today", "start": "2026-11-23T23:00", "end": "2026-11-24T00:00"},
            {"title": "All day", "start": "2026-11-24T00:00", "end": "2026-11-24T23:59", "all_day": True},
            {"title": "Tomorrow", "start": "2026-11-25T10:00"},
        ]
        post = self.client.post("/api/calendar", headers=self.auth(), json={"calendar": "Test", "events": events})
        self.assertEqual(post.status_code, 200)
        data = self.client.get(path, headers=self.auth()).json()
        self.assertGreater(data["synced_at"], 0)
        self.assertEqual([event["title"] for event in data["events"]],
                         ["All day", "Continues today", "External copy with the same name"])
        self.assertNotIn("calendar", data["events"][0])
        self.assertNotIn("from_bina", data["events"][0])


if __name__ == "__main__":
    unittest.main()
