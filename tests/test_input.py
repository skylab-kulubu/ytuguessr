"""The accepted ranges: coordinates, page numbers and scores."""
import pytest
from sqlalchemy import text

from core.config import settings
from routers import game
from tests.test_contract import PLAYER, client, play, start  # noqa: F401  (client is a fixture)

JSON = {"content-type": "application/json"}


@pytest.mark.parametrize("latitude, longitude", [
    ("NaN", "28.889"), ("41.027", "NaN"), ("Infinity", "28.889"), ("41.027", "-Infinity"), ("1e999", "28.889"),
    ('"nan"', "28.889"), ("90.1", "28.889"), ("-90.1", "28.889"), ("41.027", "180.1"), ("41.027", "-180.1"),
    ("null", "28.889"),
])
def test_coordinates_outside_the_map_are_refused(engine, client, latitude, longitude):  # noqa: F811
    start(client)
    client.post("/api/game/next")
    body = f'{{"latitude": {latitude}, "longitude": {longitude}}}'
    refused = client.post("/api/game/guess", content=body, headers=JSON)
    assert refused.status_code == 422
    assert refused.json()["detail"][0]["loc"][0] == "body"
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM guesses WHERE distance IS NOT NULL")).scalar() == 0
    # The question is still open.
    assert client.post("/api/game/guess", json={"latitude": 41.027, "longitude": 28.889}).status_code == 200


@pytest.mark.parametrize("latitude, longitude", [(90, 180), (-90, -180), (0, 0), (-41.027, -151.111)])
def test_the_whole_map_is_accepted(client, latitude, longitude):  # noqa: F811
    start(client)
    client.post("/api/game/next")
    guess = client.post("/api/game/guess", json={"latitude": latitude, "longitude": longitude})
    assert guess.status_code == 200
    assert guess.json()["distance_km"] > 0


@pytest.mark.parametrize("distance, score", [(float("nan"), 5.0), (1.0, float("nan")), (float("inf"), 0.0)])
def test_a_result_that_is_not_finite_is_stored_as_no_score(engine, client, monkeypatch, distance, score):  # noqa: F811
    monkeypatch.setattr(game, "haversine", lambda *_: distance)
    monkeypatch.setattr(game, "calculate_score", lambda *_: score)
    start(client)
    client.post("/api/game/next")
    guess = client.post("/api/game/guess", json={"latitude": 41.027, "longitude": 28.889}).json()
    assert (guess["distance_km"], guess["earned_score"], guess["current_score"]) == (-1, 0, 0)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT distance, score FROM guesses WHERE distance IS NOT NULL")).one() == (-1, 0)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_a_stored_score_that_is_not_finite_is_not_ranked(engine, client, value):  # noqa: F811
    score = play(client)["current_score"]
    with engine.begin() as conn:
        for email in (PLAYER, "baska@std.yildiz.edu.tr"):
            conn.execute(text(
                "INSERT INTO users (email, score, completed, show_name) VALUES (:e, CAST(:v AS float), true, true)"
            ), {"e": email, "v": value})
    board = client.get("/api/game/leaderboard")
    assert board.status_code == 200
    assert board.json()["leaderboard"] == [{"name": "OYUNCU", "score": score, "is_me": True}]
    assert (board.json()["total_users"], board.json()["user_rank"]) == (1, 1)


def test_the_player_of_such_a_game_can_still_see_and_finish_it(engine, client):  # noqa: F811
    start(client)
    client.post("/api/game/next")
    client.post("/api/game/guess", json={"latitude": 41.027, "longitude": 28.889})
    with engine.begin() as conn:
        conn.execute(text("UPDATE users SET score = 'NaN'"))
        conn.execute(text("UPDATE guesses SET score = 'NaN', distance = 'NaN' WHERE distance IS NOT NULL"))
    assert client.get("/api/game/status").json()["current_score"] == 0
    for _ in range(settings.LOCATION_COUNT - 1):
        client.post("/api/game/next")
        last = client.post("/api/game/guess", json={"latitude": 41.027, "longitude": 28.889})
        assert last.status_code == 200
    summary = client.get("/api/game/summary").json()
    assert summary["guesses"][0]["distance_km"] == -1 and summary["guesses"][0]["score"] == 0
    assert summary["summary"]["total_score"] == pytest.approx(last.json()["current_score"])


@pytest.mark.parametrize("page, status", [("0", 422), ("-1", 422), ("9" * 30, 422), ("abc", 422), ("1", 200), ("2", 200)])
def test_the_page_number_is_checked(client, page, status):  # noqa: F811
    assert client.get("/api/game/leaderboard", params={"page": page}).status_code == status
