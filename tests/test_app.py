"""Automated verification suite for Beru AI backend, storage, security, and endpoints."""

from __future__ import annotations

import base64
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import beru_bot
from config import Config
from database import DatabaseManager, StorageRepository


@pytest.fixture()
def isolated_client(tmp_path: Path, monkeypatch):
    """Provide a FastAPI TestClient wired to an isolated temporary SQLite database."""
    test_db = str(tmp_path / "test_beru.db")
    monkeypatch.setattr(Config, "LOCAL_DB_PATH", test_db)
    monkeypatch.setattr(Config, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(DatabaseManager, "_cloud_status", False)
    monkeypatch.setattr(DatabaseManager, "_cloud_checked_at", 1e18)
    DatabaseManager._initialized_sqlite_paths.clear()
    DatabaseManager.ensure_sqlite_schema(test_db)

    with TestClient(beru_bot.app) as client:
        yield client


def _login_user(client: TestClient, email: str = "alice@example.com", name: str = "Alice"):
    fake_idinfo = {
        "email": email,
        "email_verified": True,
        "name": name,
        "picture": "https://example.com/avatar.png",
    }
    with patch("beru_bot.id_token.verify_oauth2_token", return_value=fake_idinfo):
        res = client.post("/api/auth/google", json={"id_token": "valid-test-token"})
    assert res.status_code == 200
    return res


def test_public_routes_and_security_boundaries(isolated_client: TestClient):
    # Root and login pages load cleanly
    assert isolated_client.get("/").status_code == 200
    assert isolated_client.get("/login").status_code == 200

    # Health & config endpoints
    health = isolated_client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["storage"] == "local_sqlite"

    cfg = isolated_client.get("/api/config")
    assert cfg.status_code == 200
    assert cfg.json()["google_client_id"] == "test-client-id.apps.googleusercontent.com"

    # Sensitive project root files must NOT be exposed via /static
    assert isolated_client.get("/static/.env").status_code == 404
    assert isolated_client.get("/.env").status_code == 404

    # Protected endpoints reject unauthenticated callers
    assert isolated_client.get("/api/sessions").status_code == 401
    assert isolated_client.post("/api/chat", json={"message": "hi", "session_id": "s1"}).status_code == 401
    assert isolated_client.get("/api/master/profile").status_code == 401


def test_google_auth_session_lifecycle(isolated_client: TestClient):
    me_before = isolated_client.get("/api/me")
    assert me_before.status_code == 200
    assert me_before.json() == {"authenticated": False}

    _login_user(isolated_client, "user1@example.com", "Test User")

    me_after = isolated_client.get("/api/me")
    assert me_after.status_code == 200
    data = me_after.json()
    assert data["authenticated"] is True
    assert data["user"]["id"] == "user1@example.com"
    assert data["user"]["name"] == "Test User"

    logout = isolated_client.post("/api/logout")
    assert logout.status_code == 200
    assert isolated_client.get("/api/me").json() == {"authenticated": False}


def test_chat_history_rename_clear_delete_and_ownership(isolated_client: TestClient):
    _login_user(isolated_client, "owner@example.com", "Owner")

    # Clear on a brand-new unsaved session succeeds instead of returning 403
    clear_new = isolated_client.post("/api/clear", json={"session_id": "web_unsaved1"})
    assert clear_new.status_code == 200

    class StubBot:
        async def get_response(
            self,
            message,
            session_id,
            image_base64=None,
            model_name=None,
            master_interests=None,
            user_name="User",
            no_save=False,
        ):
            if not no_save:
                history = StorageRepository.get_messages(session_id)
                from langchain_core.messages import AIMessage, HumanMessage

                hist_obj = beru_bot.SQLiteChatMessageHistory(session_id, Config.LOCAL_DB_PATH)
                hist_obj.add_messages([HumanMessage(content=message), AIMessage(content=f"Echo: {message}")])
                assert len(history) >= 0
            return f"Echo: {message}"

    with patch("beru_bot.get_bot", return_value=StubBot()):
        # Image-only request should pass validation and default prompt cleanly
        tiny_png = base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii")
        res_img = isolated_client.post(
            "/api/chat",
            json={
                "message": "",
                "session_id": "web_sess1",
                "image": f"data:image/png;base64,{tiny_png}",
                "model": "~recursive/flint-latest:free",
            },
        )
        assert res_img.status_code == 200
        assert res_img.json()["response"] == "Echo: Analyze this image."

        # Incognito request should not create a saved session
        res_inc = isolated_client.post(
            "/api/chat",
            json={"message": "Secret question", "session_id": "incog_1", "no_save": True},
        )
        assert res_inc.status_code == 200

    sessions = isolated_client.get("/api/sessions").json()["sessions"]
    assert len(sessions) == 1
    assert sessions[0]["id"] == "web_sess1"

    # Rename preserves plain apostrophes without HTML entity corruption
    rename = isolated_client.put("/api/sessions/web_sess1/title", json={"title": "User's Python Debug"})
    assert rename.status_code == 200
    assert isolated_client.get("/api/sessions").json()["sessions"][0]["title"] == "User's Python Debug"

    # History returns saved messages
    hist = isolated_client.get("/api/history/web_sess1")
    assert hist.status_code == 200
    assert len(hist.json()["history"]) == 2
    assert hist.json()["history"][0]["role"] == "user"
    assert hist.json()["history"][1]["role"] == "beru"

    # Another user cannot read, rename, clear, or delete owner's session
    _login_user(isolated_client, "other@example.com", "Other")
    assert isolated_client.get("/api/history/web_sess1").status_code == 403
    assert isolated_client.put("/api/sessions/web_sess1/title", json={"title": "Hijacked"}).status_code == 403
    assert isolated_client.post("/api/clear", json={"session_id": "web_sess1"}).status_code == 403
    assert isolated_client.delete("/api/sessions/web_sess1").status_code == 403

    # Owner clears & deletes session cleanly (including message_store rows)
    _login_user(isolated_client, "owner@example.com", "Owner")
    assert isolated_client.post("/api/clear", json={"session_id": "web_sess1"}).status_code == 200
    assert isolated_client.get("/api/history/web_sess1").json()["history"] == []
    assert isolated_client.delete("/api/sessions/web_sess1").status_code == 200
    assert isolated_client.get("/api/history/web_sess1").status_code == 404


def test_master_profile_and_chat_validation(isolated_client: TestClient):
    _login_user(isolated_client, "prof@example.com", "Prof")

    StorageRepository.update_master_profile("prof@example.com", ["FastAPI", "PostgreSQL"])
    res = isolated_client.get("/api/master/profile")
    assert res.status_code == 200
    assert set(res.json()["interests"]) == {"FastAPI", "PostgreSQL"}

    del_res = isolated_client.delete("/api/master/profile")
    assert del_res.status_code == 200
    assert isolated_client.get("/api/master/profile").json()["interests"] == []

    # Empty message AND no image rejected cleanly with 422
    bad_chat = isolated_client.post("/api/chat", json={"message": "   ", "session_id": "web_bad"})
    assert bad_chat.status_code == 422

    # Invalid image URI rejected cleanly
    bad_img = isolated_client.post(
        "/api/chat",
        json={"message": "hi", "session_id": "web_bad", "image": "data:text/html;base64,PGgxPg=="},
    )
    assert bad_img.status_code == 422


def test_models_endpoint_and_image_helpers(isolated_client: TestClient):
    res = isolated_client.get("/api/models")
    assert res.status_code == 200
    payload = res.json()
    assert isinstance(payload["models"], list)
    assert len(payload["models"]) >= 1
    assert "provider" in payload and "default_model" in payload
    assert all("lyria" not in m.lower() and "toolcall" not in m.lower() for m in payload["models"])

    assert beru_bot._normalize_image_url("QUJD") == "data:image/jpeg;base64,QUJD"
    assert beru_bot._normalize_image_url("data:image/png;base64,QUJD") == "data:image/png;base64,QUJD"
    extracted = beru_bot._extract_display_message(
        [
            {"type": "text", "text": "Look at {braces}"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}},
        ]
    )
    assert extracted["content"] == "Look at {braces}"
    assert extracted["image"] == "data:image/png;base64,QUJD"


def test_bot_falls_back_to_default_model_when_selected_model_fails(isolated_client: TestClient):
    bot = beru_bot.BeruBot()
    calls = []

    def fake_invoke(active_llm, system_prompt, message, session_id, image_data_url, no_save, conn=None):
        calls.append(active_llm)
        if active_llm is not bot.llm:
            raise RuntimeError("Upstream 429 rate limit")
        return "Fallback reply OK"

    import asyncio

    with patch.object(bot, "_invoke_with_history", side_effect=fake_invoke):
        out = asyncio.run(
            bot.get_response("Hello", "web_fb_1", model_name="google/gemma-4-31b-it:free", no_save=True)
        )
    assert out == "Fallback reply OK"
    assert len(calls) == 2
    assert calls[1] is bot.llm


def test_transcribe_endpoint_with_pyav_and_mocked_whisper(isolated_client: TestClient):
    import io
    import wave

    _login_user(isolated_client, "voice@example.com", "Voice User")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(16000)
        wav_file.writeframes(b"\x01\x00" * 3200)
    wav_bytes = buf.getvalue()

    class FakeSegment:
        def __init__(self, text):
            self.text = text

    class FakeWhisperModel:
        def transcribe(self, audio_arr, **_kwargs):
            assert audio_arr.shape[0] == 3200
            return [FakeSegment("Hello Beru")], None

    with patch("beru_bot.get_whisper_model", return_value=("faster_whisper", FakeWhisperModel())):
        res = isolated_client.post(
            "/api/transcribe",
            files={"audio": ("recording.wav", wav_bytes, "audio/wav")},
        )
    assert res.status_code == 200
    assert res.json() == {"status": "success", "text": "Hello Beru"}

