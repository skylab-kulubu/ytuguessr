"""What the frontend relies on (src/lib/api.js on the production branch): paths, status codes,
response fields, the session cookie and CORS. A dependency update must not change any of it."""
import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from core.config import settings
from core.utils import create_jwt
from main import app

PLAYER = "oyuncu@std.yildiz.edu.tr"


@pytest.fixture
def client(engine, monkeypatch):
    monkeypatch.setattr(settings, "_valid_emails", {PLAYER}, raising=False)
    with engine.begin() as conn:
        for i in range(settings.LOCATION_COUNT):
            conn.execute(text(
                "INSERT INTO locations (image_url, lat, lng) VALUES (:url, 41.027, 28.889)"
            ), {"url": f"https://example.invalid/{i}.jpg"})
    # https: the session cookie is secure.
    return TestClient(app, base_url="https://testserver")


def token(payload, secret=None, alg="HS256"):
    """A JWT built by hand, so the checks below do not depend on the library that verifies it."""
    def b64(raw):
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    digest = {"HS256": hashlib.sha256, "HS512": hashlib.sha512}.get(alg)
    body = b64(json.dumps({"alg": alg, "typ": "JWT"}).encode()) + "." + b64(json.dumps(payload).encode())
    key = (settings.JWT_SECRET if secret is None else secret).encode()
    return body + "." + (b64(hmac.new(key, body.encode(), digest).digest()) if digest else "")


def start(client, **body):
    return client.post("/api/game/start", json={"school_mail": PLAYER, "show_name": True, **body})


def play(client):
    assert start(client).status_code == 200
    for _ in range(settings.LOCATION_COUNT):
        assert client.post("/api/game/next").status_code == 200
        guess = client.post("/api/game/guess", json={"latitude": 41.027, "longitude": 28.889})
        assert guess.status_code == 200
    return guess.json()


def test_a_whole_game(client):
    assert client.get("/api/game/status").json() == {"has_active_game": False}

    started = start(client)
    assert started.json() == {"message": "Oyun başlatıldı."}
    cookie = started.headers["set-cookie"]
    assert cookie.startswith("session=")
    assert cookie.split("; ", 1)[1] == "HttpOnly; Max-Age=2592000; Path=/; SameSite=lax; Secure"

    assert start(client, again=True).status_code == 400  # the game is not finished
    assert client.get("/api/game/summary").status_code == 400

    score = 0
    for number in range(1, settings.LOCATION_COUNT + 1):
        question = client.post("/api/game/next").json()
        assert set(question) == {"question_number", "image_url", "time_left"}
        assert question["question_number"] == number
        assert 0 < question["time_left"] <= settings.QUESTION_DURATION

        status = client.get("/api/game/status").json()
        assert status == {
            "has_active_game": True, "email": PLAYER, "current_score": score, "question_number": number,
        }

        guess = client.post("/api/game/guess", json={"latitude": 41.027, "longitude": 28.889}).json()
        assert set(guess) == {
            "question_number", "current_score", "earned_score", "distance_km", "actual_lat", "actual_lng", "time_sec",
        }
        assert (guess["question_number"], guess["distance_km"]) == (number, 0)
        assert (guess["actual_lat"], guess["actual_lng"]) == (41.027, 28.889)
        assert 900 < guess["earned_score"] <= 1000
        score = guess["current_score"]

    assert client.post("/api/game/next").json() == {"message": "Tüm konumlar işaretlendi."}
    assert client.post("/api/game/guess", json={"latitude": 41, "longitude": 28}).status_code == 400
    assert client.get("/api/game/status").json() == {"has_active_game": False, "email": PLAYER}

    summary = client.get("/api/game/summary").json()
    assert set(summary) == {"summary", "guesses"}
    assert set(summary["summary"]) == {"total_distance_km", "total_time_sec", "total_score"}
    assert summary["summary"]["total_score"] == pytest.approx(score)
    assert len(summary["guesses"]) == settings.LOCATION_COUNT
    assert all(set(g) == {"distance_km", "time_sec", "score"} for g in summary["guesses"])

    assert client.post("/api/game/start", json={"again": True}).status_code == 200
    assert client.get("/api/game/stats").json() == {
        "total_games": 2, "unique_users": 1, "total_locations": settings.LOCATION_COUNT,
    }


def test_leaderboards(client):
    score = play(client)["current_score"]
    now = datetime.now(timezone.utc)
    starts_at, ends_at = (now - timedelta(hours=1)).replace(microsecond=0), (now + timedelta(hours=1)).replace(microsecond=0)
    created = client.post("/api/admin/events", params={"key": settings.ADMIN_SECRET}, json={
        "slug": "artlab", "name": "ARTLAB", "starts_at": starts_at.isoformat(), "ends_at": ends_at.isoformat(),
    })
    assert created.status_code == 200

    events = client.get("/api/game/events").json()
    assert set(events) == {"events"} and len(events["events"]) == 1
    artlab = events["events"][0]
    assert set(artlab) == {"slug", "name", "starts_at", "ends_at", "status"}
    assert (artlab["slug"], artlab["name"], artlab["status"]) == ("artlab", "ARTLAB", "active")
    # ISO 8601 with the offset (the database's time zone decides which).
    assert datetime.fromisoformat(artlab["starts_at"]) == starts_at
    assert datetime.fromisoformat(artlab["ends_at"]) == ends_at

    general = {
        "page": 1, "total_pages": 1, "total_users": 1,
        "leaderboard": [{"name": "OYUNCU", "score": score, "is_me": True}],
        "user_rank": 1,
    }
    assert client.get("/api/game/leaderboard", params={"page": 1}).json() == general
    event = client.get("/api/game/leaderboard", params={"page": 1, "event": "artlab"})
    assert event.json() == {**general, "event": artlab}


@pytest.mark.parametrize("mail, status", [
    ("baska@std.yildiz.edu.tr", 400),  # not on the list
    ("OYUNCU@std.yildiz.edu.tr", 200),
    ("oyuncu@", 422),
    ("oyuncu", 422),
    (None, 400),
])
def test_the_school_mail_is_checked(client, mail, status):
    response = start(client, school_mail=mail)
    assert response.status_code == status
    assert ("set-cookie" in response.headers) == (status == 200)
    if mail == "baska@std.yildiz.edu.tr":
        assert response.json() == {"detail": "Sadece geçerli okul mailleri ile giriş yapılabilir."}


def test_a_session_signed_with_our_secret_is_accepted(client):
    start(client)
    client.cookies.clear()
    client.cookies.set("session", token({"id": 1, "timestamp": time.time()}))
    assert client.get("/api/game/status").json()["email"] == PLAYER
    client.cookies.clear()
    client.cookies.set("session", create_jwt(1))
    assert client.get("/api/game/status").json()["email"] == PLAYER


@pytest.mark.parametrize("session", [
    None,
    "",
    "bozuk",
    "a.b.c",
    token({"id": 1}, secret="baska-sir"),
    token({"id": 1}, secret=""),
    token({"id": 1}, alg="none"),
    token({"id": 1}, alg="HS512"),
    token({"id": 1}) + "A",
    token({"id": 1, "exp": 1}),  # expired
    token({"id": 999}),
    token({"timestamp": 1}),
], ids=[
    "no-cookie", "empty", "not-a-jwt", "not-base64", "other-secret", "empty-secret", "alg-none", "alg-hs512",
    "changed-signature", "expired", "unknown-player", "no-player",
])
def test_other_sessions_are_refused(client, session):
    start(client)
    client.cookies.clear()
    headers = {} if session is None else {"cookie": f"session={session}"}
    for method, path in (("POST", "/next"), ("GET", "/summary")):
        assert client.request(method, f"/api/game{path}", headers=headers).status_code == 401
    assert client.post("/api/game/guess", json={"latitude": 41, "longitude": 28}, headers=headers).status_code == 401
    assert client.post("/api/game/start", json={"again": True}, headers=headers).status_code == 401
    assert client.get("/api/game/status", headers=headers).json() == {"has_active_game": False}


def test_the_admin_key_comes_in_a_header_or_in_the_address(client):
    def status(**kwargs):
        return client.get("/api/admin/events", **kwargs).status_code
    assert status(headers={"X-Admin-Key": settings.ADMIN_SECRET}) == 200
    assert status(params={"key": settings.ADMIN_SECRET}) == 200
    assert status(headers={"X-Admin-Key": "yanlis"}) == 401
    assert status(headers={"X-Admin-Key": ""}) == 401
    assert status(params={"key": "yanlış"}) == 401
    # The header decides when both are there.
    assert status(headers={"X-Admin-Key": "yanlis"}, params={"key": settings.ADMIN_SECRET}) == 401


@pytest.mark.parametrize("secret", [None, ""])
def test_without_a_configured_key_the_admin_routes_are_closed(client, monkeypatch, secret):
    monkeypatch.setattr(settings, "ADMIN_SECRET", secret)
    assert client.get("/api/admin/events", params={"key": ""}).status_code == 401
    assert client.get("/api/admin/events", headers={"X-Admin-Key": ""}).status_code == 401


@pytest.mark.parametrize("params", [{}, {"key": ""}, {"key": "yanlis"}], ids=["no-key", "empty-key", "wrong-key"])
@pytest.mark.parametrize("host", ["testserver", "testserver/api/game/stats?x="], ids=["host", "malformed-host"])
def test_the_admin_routes_need_the_key_whatever_the_host_header(client, params, host):
    for method, path in (("GET", "/locations"), ("GET", "/events"), ("DELETE", "/reset")):
        response = client.request(method, f"/api/admin{path}", params=params, headers={"host": host})
        assert response.status_code == 401


def test_cors_lets_only_the_frontend_in(client):
    headers = {"access-control-request-method": "POST", "access-control-request-headers": "content-type"}
    allowed = client.options("/api/game/start", headers={**headers, "origin": settings.DOMAIN})
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == settings.DOMAIN
    assert allowed.headers["access-control-allow-credentials"] == "true"
    assert allowed.headers["access-control-allow-headers"] == "content-type"

    refused = client.options("/api/game/start", headers={**headers, "origin": "https://example.invalid"})
    assert refused.status_code == 400
    assert "access-control-allow-origin" not in refused.headers

    failed = client.post("/api/game/next", headers={"origin": settings.DOMAIN})
    assert failed.status_code == 401
    assert failed.headers["access-control-allow-origin"] == settings.DOMAIN
