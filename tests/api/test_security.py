"""Local-only security: Host, Origin, token, no CORS, WebSockets, dev mode, CLI.

Every app uses a tmp_path database; nothing here touches data/jobs.db.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from job_agent.api import __main__ as cli
from job_agent.api.app import create_app
from job_agent.api.security import LocalOnlyMiddleware, LocalPolicy, token_matches
from job_agent.tracker import db
from job_agent.tracker import repository as repo

TOKEN = "X-Job-Agent-Token"
NEW_JOB = {"company": "New Co", "title": "AE"}

# Every POST endpoint, with a body that succeeds (or fails for a non-security
# reason) when authorized.
POSTS = [
    ("/api/jobs", NEW_JOB),
    ("/api/jobs/1/status", {"status": "tailored"}),
    ("/api/jobs/1/undo", None),  # 409 when authorized (nothing to undo), never 403
    ("/api/companies", {"name": "Riverlark", "board_kind": "greenhouse", "board": "riverlark"}),
    ("/api/companies/preview", {"board_kind": "greenhouse", "board": "river lark"}),  # 422, no request
    ("/api/companies/1/check", None),   # 404 when authorized: no company 1, so no request
    ("/api/postings/1/add", None),      # 404 when authorized: no posting 1, so no request
]


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "security.db"
    conn = db.connect(path)
    repo.add_job(conn, "Acme", "AE")  # job 1, status found
    conn.close()
    return path


@pytest.fixture
def app(db_path: Path):
    return create_app(db_path)


@pytest.fixture
def client(app, local_client) -> TestClient:
    return local_client(app)


def db_state(db_path: Path) -> tuple:
    conn = db.connect(db_path)
    try:
        jobs = [(j.id, j.status) for j in repo.list_jobs(conn)]
        return jobs, len(repo.get_history(conn, 1))
    finally:
        conn.close()


def assert_rejected(response, status: int, error: str) -> None:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error", "message", "existing_job_id"}
    assert body["error"] == error


def no_cors_headers(response) -> bool:
    return not any(h.lower().startswith("access-control-") for h in response.headers)


# --- Host -----------------------------------------------------------------------

BAD_HOSTS = [
    "evil.example",
    "evil.example:8765",  # DNS rebinding: hostile name, our port
    "127.0.0.1",  # no port
    "localhost:9999",
    "127.0.0.1:5173",  # Vite port while dev mode is off
    "0.0.0.0:8765",
    "[::1]:8765",
    "LOCALHOST:8765",
]


@pytest.mark.parametrize("host", BAD_HOSTS)
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/summary"),
        ("GET", "/api/session"),
        ("GET", "/api/nope"),
        ("POST", "/api/jobs"),
    ],
)
def test_wrong_host_is_rejected_before_routing(
    client: TestClient, db_path: Path, host: str, method: str, path: str
) -> None:
    before = db_state(db_path)
    response = client.request(method, path, headers={"host": host}, json=NEW_JOB)
    assert_rejected(response, 400, "invalid_host")  # even /api/nope: checked before routing
    assert "token" not in response.text
    assert db_state(db_path) == before


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765"])
def test_allowed_hosts(client: TestClient, host: str) -> None:
    assert client.get("/api/summary", headers={"host": host}).status_code == 200


def test_allowed_host_follows_the_configured_port(db_path: Path) -> None:
    client = TestClient(create_app(db_path, port=9000), base_url="http://127.0.0.1:9000")
    assert client.get("/api/summary").status_code == 200
    response = client.get("/api/summary", headers={"host": "127.0.0.1:8765"})
    assert_rejected(response, 400, "invalid_host")


# --- Origin ---------------------------------------------------------------------

FOREIGN_ORIGINS = [
    "https://evil.example",
    "http://evil.example:8765",
    "null",  # sandboxed iframes, file:// pages
    "http://127.0.0.1:5173",  # Vite while dev mode is off
    "https://127.0.0.1:8765",  # wrong scheme
]


@pytest.mark.parametrize("origin", FOREIGN_ORIGINS)
@pytest.mark.parametrize(("path", "body"), POSTS)
def test_mismatched_origin_rejected_even_with_token(
    client: TestClient, db_path: Path, origin: str, path: str, body
) -> None:
    before = db_state(db_path)
    response = client.post(path, json=body, headers={"origin": origin})
    assert_rejected(response, 403, "origin_not_allowed")
    assert db_state(db_path) == before


@pytest.mark.parametrize("origin", ["http://127.0.0.1:8765", "http://localhost:8765"])
def test_own_origin_allowed(client: TestClient, origin: str) -> None:
    assert client.post("/api/jobs", json=NEW_JOB, headers={"origin": origin}).status_code == 201


def test_missing_origin_allowed_with_token(client: TestClient) -> None:
    # Browsers always send Origin cross-site; no Origin means a non-browser
    # client, which still needs the token.
    assert client.post("/api/jobs", json=NEW_JOB).status_code == 201


def test_reads_with_foreign_origin_get_no_cors_headers(client: TestClient) -> None:
    response = client.get("/api/session", headers={"origin": "https://evil.example"})
    assert response.status_code == 200  # the browser itself blocks the other site from reading it
    assert no_cors_headers(response)


def test_no_cors_middleware_and_preflights_never_approved(app, local_client) -> None:
    assert [m.cls for m in app.user_middleware] == [LocalOnlyMiddleware]
    client = local_client(app, with_token=False)  # browsers send no custom headers on a preflight
    preflight = {"access-control-request-method": "POST", "access-control-request-headers": TOKEN}
    foreign = client.options("/api/jobs", headers={"origin": "https://evil.example", **preflight})
    assert_rejected(foreign, 403, "origin_not_allowed")
    assert no_cors_headers(foreign)
    own = client.options("/api/jobs", headers={"origin": "http://127.0.0.1:8765", **preflight})
    assert_rejected(own, 403, "invalid_token")
    assert no_cors_headers(own)


# --- Methods: only GET and HEAD skip the Origin and token checks ------------------

@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "PROPFIND"])
@pytest.mark.parametrize("path", ["/api/jobs", "/api/jobs/1", "/api/nope"])
def test_every_method_except_get_and_head_needs_the_token(
    app, local_client, method: str, path: str
) -> None:
    client = local_client(app, with_token=False)
    assert_rejected(client.request(method, path), 403, "invalid_token")


@pytest.mark.parametrize("method", ["PUT", "PATCH", "DELETE"])
def test_other_methods_check_origin_too(client: TestClient, method: str) -> None:
    response = client.request(method, "/api/jobs/1", headers={"origin": "https://evil.example"})
    assert_rejected(response, 403, "origin_not_allowed")


def test_get_and_head_need_no_token(app, local_client) -> None:
    client = local_client(app, with_token=False)
    for path in ("/api/session", "/api/summary", "/api/jobs", "/api/jobs/1"):
        assert client.get(path).status_code == 200, path
        assert client.head(path).status_code in (200, 405), path  # never a security rejection


# --- Token ----------------------------------------------------------------------

@pytest.mark.parametrize(("path", "body"), POSTS)
@pytest.mark.parametrize("token", [None, "", "wrong", "x" * 43])
def test_missing_or_wrong_token_rejected_on_every_post(
    app, local_client, db_path: Path, path: str, body, token: str | None
) -> None:
    client = local_client(app, with_token=False)
    headers = {} if token is None else {TOKEN: token}
    before = db_state(db_path)
    assert_rejected(client.post(path, json=body, headers=headers), 403, "invalid_token")
    assert db_state(db_path) == before


@pytest.mark.parametrize(("path", "body"), POSTS)
def test_nearly_right_token_rejected(app, client: TestClient, path: str, body) -> None:
    real = app.state.token
    for fake in (real[:-1], real + "x", real[::-1], " " + real, real.swapcase()):
        if fake == real:
            continue
        response = client.post(path, json=body, headers={TOKEN: fake})
        assert_rejected(response, 403, "invalid_token")


@pytest.mark.parametrize(
    ("path", "body", "status"),
    [(*POSTS[0], 201), (*POSTS[1], 200), (*POSTS[2], 409),
     (*POSTS[3], 201), (*POSTS[4], 422), (*POSTS[5], 404), (*POSTS[6], 404)],
)
def test_valid_token_reaches_every_post(client: TestClient, path: str, body, status: int) -> None:
    response = client.post(path, json=body)
    assert response.status_code == status
    assert response.json().get("error") != "route_not_found"   # a real route, not a 404 for any path


def test_token_in_url_is_not_accepted(app, local_client) -> None:
    client = local_client(app, with_token=False)
    response = client.post(f"/api/jobs?token={app.state.token}", json=NEW_JOB)
    assert_rejected(response, 403, "invalid_token")


def test_session_returns_the_token_uncached(app, client: TestClient) -> None:
    response = client.get("/api/session")
    assert response.json()["token"] == app.state.token
    assert response.headers["cache-control"] == "no-store"


def test_token_differs_between_create_app_calls(db_path: Path) -> None:
    tokens = {create_app(db_path).state.token for _ in range(5)}
    assert len(tokens) == 5
    assert all(len(t) == 43 for t in tokens)  # 32 random bytes, URL-safe base64


def test_token_comparison() -> None:
    assert token_matches("abc", "abc")
    assert not token_matches(None, "abc")
    assert not token_matches("", "abc")
    assert not token_matches("abd", "abc")
    assert not token_matches("é", "abc")  # non-ASCII doesn't crash the comparison


def test_token_never_logged(app, client: TestClient, local_client, caplog) -> None:
    caplog.set_level(logging.DEBUG)
    client.post("/api/jobs", json=NEW_JOB)
    client.post("/api/jobs/1/status", json={"status": "applied"})  # 409 path
    local_client(app, with_token=False).post("/api/jobs", json=NEW_JOB)  # rejected path
    assert app.state.token not in caplog.text


# --- Non-HTTP scopes ------------------------------------------------------------

@pytest.mark.parametrize("host", ["127.0.0.1:8765", "evil.example"])
def test_websockets_are_always_refused(app, local_client, host: str) -> None:
    client = local_client(app, with_token=False)
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/api/session", headers={"host": host}):
            pass
    assert closed.value.code == 1008  # policy violation


def test_lifespan_passes_through(app, local_client) -> None:
    # Entering the client as a context manager runs startup and shutdown.
    with local_client(app) as client:
        assert client.get("/api/summary").status_code == 200


def test_unknown_scope_type_is_an_error() -> None:
    async def downstream(scope, receive, send) -> None:
        raise AssertionError("must not be reached")

    middleware = LocalOnlyMiddleware(downstream, LocalPolicy.for_port(8765, token="t"))
    with pytest.raises(RuntimeError, match="Unsupported ASGI scope type"):
        asyncio.run(middleware({"type": "carrier-pigeon"}, None, None))


# --- Dev mode -------------------------------------------------------------------

def test_dev_is_off_by_default(db_path: Path, local_client) -> None:
    app = create_app(db_path)
    assert app.state.dev is False
    response = local_client(app).get("/api/summary", headers={"host": "localhost:5173"})
    assert_rejected(response, 400, "invalid_host")


def test_dev_mode_allows_the_vite_origin(db_path: Path, local_client) -> None:
    client = local_client(create_app(db_path, dev=True))
    for host in ("localhost:5173", "127.0.0.1:5173"):
        headers = {"host": host, "origin": f"http://{host}"}
        response = client.post("/api/jobs", json={"company": host, "title": "AE"}, headers=headers)
        assert response.status_code == 201
    foreign = client.post("/api/jobs", json=NEW_JOB, headers={"origin": "https://evil.example"})
    assert_rejected(foreign, 403, "origin_not_allowed")


# --- CLI ------------------------------------------------------------------------

def test_cli_defaults_ignore_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("JOB_AGENT_DEV", "DEV", "DEV_MODE", "JOB_AGENT_PORT"):
        monkeypatch.setenv(name, "1")  # environment variables have no effect
    args = cli.parse_args([])
    assert args.dev is False and args.port == 8765


@pytest.mark.parametrize("port", ["0", "70000", "abc", "-1"])
def test_cli_rejects_bad_ports(port: str) -> None:
    with pytest.raises(SystemExit):
        cli.parse_args(["--port", port])


@pytest.mark.parametrize(
    ("argv", "dev", "port"),
    [([], False, 8765), (["--dev"], True, 8765), (["--dev", "--port", "9000"], True, 9000)],
)
def test_cli_binds_loopback_and_announces_dev_mode(
    monkeypatch: pytest.MonkeyPatch, capsys, argv: list[str], dev: bool, port: int
) -> None:
    calls = []
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, **kw: calls.append((app, kw)))
    cli.main(argv)
    [(app, kwargs)] = calls
    assert kwargs == {"host": "127.0.0.1", "port": port}
    assert app.state.dev is dev
    out = capsys.readouterr().out
    assert ("DEV MODE" in out) is dev
    assert app.state.token not in out  # the token is never printed
