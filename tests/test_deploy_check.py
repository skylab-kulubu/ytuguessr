"""scripts/wait-for-commit.sh: a deploy is green only when the new version answers."""
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from core.config import settings
from tests.test_contract import client  # noqa: F401  (a fixture)

SCRIPT = Path(__file__).parent.parent / "scripts" / "wait-for-commit.sh"
OLD, NEW = "a" * 40, "b" * 40
STATS = b'{"total_games":1,"unique_users":1,"total_locations":5}'


@pytest.fixture
def wait_for_new():
    """Runs the check against a server that gives these answers in turn, the last one for good."""
    servers = []

    def run(*answers, attempts=3):
        left = list(answers)

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                status, commit, body = left.pop(0) if len(left) > 1 else left[0]
                self.send_response(status)
                if commit:
                    self.send_header("x-commit", commit)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return subprocess.run(
            [str(SCRIPT), f"http://127.0.0.1:{server.server_port}/api/game/stats", NEW],
            env={"PATH": "/usr/bin:/bin", "ATTEMPTS": str(attempts), "DELAY": "0"},
            capture_output=True, text=True, timeout=30,
        )

    yield run
    for server in servers:
        server.shutdown()
        server.server_close()


def test_it_waits_while_the_old_version_answers(wait_for_new):
    # Before the header, then another commit, then a restart, then the new version.
    result = wait_for_new((200, None, STATS), (200, OLD, STATS), (502, None, b"Bad Gateway"), (200, NEW, STATS),
                          attempts=4)
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize("answer, last", [
    ((200, None, STATS), "200 from a version that does not tell its commit"),
    ((200, OLD, STATS), f"200 from {OLD}"),
    ((500, NEW, b"{}"), f"500 from {NEW}"),
], ids=["before-the-header", "another-commit", "new-but-broken"])
def test_it_fails_when_the_new_version_never_answers(wait_for_new, answer, last):
    result = wait_for_new(answer)
    assert result.returncode == 1
    assert f"does not serve {NEW} (last: {last})" in result.stdout


def test_stats_tells_the_commit(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "GIT_SHA", "")
    plain = client.get("/api/game/stats")
    assert "x-commit" not in plain.headers

    monkeypatch.setattr(settings, "GIT_SHA", NEW)
    told = client.get("/api/game/stats")
    assert told.headers["x-commit"] == NEW
    assert told.json() == plain.json()
