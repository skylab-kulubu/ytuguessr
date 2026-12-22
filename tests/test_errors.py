"""Every error carries a code. The status codes and the Turkish detail texts are what they were before the codes."""
import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from core.config import settings
from main import app
from tests.test_contract import PLAYER, client, play, start, token  # noqa: F401  (client is a fixture)

ADMIN = {"X-Admin-Key": settings.ADMIN_SECRET}
GUESS = {"latitude": 41.027, "longitude": 28.889}
EVENT = {"slug": "artlab", "name": "ARTLAB", "starts_at": "2026-11-26", "ends_at": "2026-11-29"}


def refused(response, status, code, detail):
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert (body["status"], body["code"], body["detail"]) == (status, code, detail)
    assert set(body) == {"type", "title", "status", "detail", "code"}


@pytest.mark.parametrize("session, code, detail", [
    (None, "token_missing", "Token eksik."),
    ("bozuk", "token_invalid", "Oturum doğrulaması başarısız."),
    (token({"timestamp": 1}), "token_subject_missing", "JWT içinde kullanıcı bilgisi bulunamadı."),
    (token({"id": 999}), "user_not_registered", "Kullanıcı sistemde kayıtlı değil."),
], ids=["no-cookie", "not-a-jwt", "no-player", "unknown-player"])
def test_a_refused_session(client, session, code, detail):  # noqa: F811
    headers = {} if session is None else {"cookie": f"session={session}"}
    refused(client.post("/api/game/next", headers=headers), 401, code, detail)
    refused(client.post("/api/game/start", json={"again": True}, headers=headers),
            401, "session_invalid", "Oturum geçersiz.")


def test_a_refused_start(client):  # noqa: F811
    refused(start(client, school_mail=None), 400, "school_mail_required", "Okul maili gereklidir.")
    refused(start(client, school_mail="baska@std.yildiz.edu.tr"),
            400, "school_mail_invalid", "Sadece geçerli okul mailleri ile giriş yapılabilir.")


def test_a_refused_move(client):  # noqa: F811
    start(client)
    refused(client.post("/api/game/guess", json=GUESS),
            400, "question_not_started", "Soru başlatılmadan tahmin yapılamaz.")
    refused(client.post("/api/game/start", json={"again": True}),
            400, "game_in_progress", "Oyun tamamlanmadan tekrar başlatılamaz.")
    refused(client.get("/api/game/summary"), 400, "game_not_finished", "Kullanıcı oyunu henüz tamamlamamış.")
    play(client)
    refused(client.post("/api/game/guess", json=GUESS),
            400, "no_locations_left", "Tahmin yapılacak konum kalmadı.")


def test_admin_refusals(client):  # noqa: F811
    refused(client.get("/api/admin/events"), 401, "admin_key_required", "Admin key gereklidir.")
    refused(client.get("/api/admin/events", headers={"X-Admin-Key": "yanlis"}),
            401, "admin_key_invalid", "Yetkisiz erişim.")
    for method in ("PUT", "DELETE"):
        body = {"json": {}} if method == "PUT" else {}
        refused(client.request(method, "/api/admin/locations/999", headers=ADMIN, **body),
                404, "location_not_found", "Konum bulunamadı.")
        refused(client.request(method, "/api/admin/events/999", headers=ADMIN, **body),
                404, "event_not_found", "Etkinlik bulunamadı.")

    event_id = client.post("/api/admin/events", headers=ADMIN, json=EVENT).json()["id"]
    refused(client.post("/api/admin/events", headers=ADMIN, json=EVENT),
            409, "event_slug_taken", "Bu slug ile bir etkinlik zaten var.")
    refused(client.put(f"/api/admin/events/{event_id}", headers=ADMIN, json={"ends_at": "2026-11-20"}),
            422, "event_range_invalid", "ends_at, starts_at'tan sonra olmalı.")
    refused(client.get("/api/game/leaderboard", params={"event": "yok"}),
            404, "event_not_found", "Etkinlik bulunamadı.")


def test_the_frameworks_own_refusals(client):  # noqa: F811
    refused(client.get("/api/yok"), 404, "route_not_found", "Not Found")
    wrong_method = client.get("/api/game/start")
    refused(wrong_method, 405, "method_not_allowed", "Method Not Allowed")
    assert wrong_method.headers["allow"] == "POST"

    invalid = start(client, school_mail="oyuncu")
    assert invalid.status_code == 422
    assert set(invalid.json()) == {"detail", "code"}
    assert invalid.json()["code"] == "validation_failed"
    assert invalid.json()["detail"][0]["loc"] == ["body", "school_mail"]


def test_a_failed_reset_tells_only_the_log_why(client, monkeypatch, caplog):  # noqa: F811
    def fail(self):
        raise RuntimeError("gizli ayrıntı")
    monkeypatch.setattr(Session, "commit", fail)
    with caplog.at_level(logging.ERROR):
        response = client.delete("/api/admin/reset", headers=ADMIN)
    refused(response, 500, "internal_error", "Veriler silinirken hata oluştu.")
    assert "gizli" not in response.text
    assert "gizli ayrıntı" in caplog.text


def test_an_unexpected_error_does_not_leak(client, monkeypatch):  # noqa: F811
    def fail(self, *_args, **_kwargs):
        raise RuntimeError("gizli ayrıntı")
    monkeypatch.setattr(Session, "query", fail)
    quiet = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
    response = quiet.get("/api/game/stats")
    refused(response, 500, "internal_error", "Beklenmeyen bir hata oluştu.")
    assert "gizli" not in response.text


@pytest.mark.parametrize("origin, allowed", [(settings.DOMAIN, True), ("https://baska.example", False)])
def test_the_frontend_can_read_an_unexpected_error(client, monkeypatch, origin, allowed):  # noqa: F811
    def fail(self, *_args, **_kwargs):
        raise RuntimeError("gizli ayrıntı")
    monkeypatch.setattr(Session, "query", fail)
    quiet = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
    response = quiet.get("/api/game/stats", headers={"Origin": origin})
    refused(response, 500, "internal_error", "Beklenmeyen bir hata oluştu.")
    assert response.headers.get("access-control-allow-origin") == (origin if allowed else None)
    assert response.headers["access-control-allow-credentials"] == "true"


def test_a_failed_statement_keeps_the_players_data_out_of_the_log(client, engine):  # noqa: F811
    """The server logs the raised exception with its text."""
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE users RENAME COLUMN ip_address TO ip_address_moved"))
    try:
        with pytest.raises(ProgrammingError) as failed:
            start(client)
    finally:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE users RENAME COLUMN ip_address_moved TO ip_address"))
    assert "INSERT INTO users" in str(failed.value)
    assert PLAYER not in str(failed.value)
    assert "testclient" not in str(failed.value)  # the client address TestClient sends
