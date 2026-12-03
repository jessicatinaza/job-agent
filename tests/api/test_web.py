"""Serving the built front end: fallback, /api exclusion, traversal, caching,
security headers, Host, token. Every app uses tmp_path; nothing touches data/."""

from __future__ import annotations

from pathlib import Path

import pytest

from job_agent.api.app import create_app
from job_agent.api.security import SECURITY_HEADERS

BASE = "http://127.0.0.1:8765"  # absolute URLs for "//..." paths (httpx reads "//x" as a host)
INDEX = "<!doctype html><title>Pipeline</title><div id=root></div>"
ASSET = "console.log('app')"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    """A fake built front end, plus files that must never be served."""
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text(INDEX)
    (d / "assets" / "index-abc123.js").write_text(ASSET)
    (d / "favicon.svg").write_text("<svg/>")
    (d / ".env").write_text("HIDDEN=1")
    (tmp_path / "secret.txt").write_text("OUTSIDE DIST")
    return d


@pytest.fixture
def app(tmp_path: Path, dist: Path):
    return create_app(tmp_path / "web.db", web_dist=dist)


@pytest.fixture
def client(app, local_client):
    return local_client(app)  # with token, so non-GET requests reach routing


def assert_json_404(response) -> None:
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"] == "route_not_found"


# --- Serving and fallback ----------------------------------------------------------

def test_root_serves_index_uncached(client) -> None:
    r = client.get("/")
    assert r.status_code == 200 and r.text == INDEX
    assert r.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", ["/board", "/board/12", "/jobs/7/history", "/apiary", "//board"])
def test_client_routes_fall_back_to_index(client, path: str) -> None:
    r = client.get(BASE + path)
    assert r.status_code == 200 and r.text == INDEX
    assert r.headers["cache-control"] == "no-store"


def test_hashed_assets_are_cached_long(client) -> None:
    r = client.get("/assets/index-abc123.js")
    assert r.status_code == 200 and r.text == ASSET
    assert r.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_other_files_revalidate(client) -> None:
    assert client.get("/favicon.svg").headers["cache-control"] == "no-cache"


def test_missing_file_with_extension_is_json_404(client) -> None:
    assert_json_404(client.get("/assets/missing.js"))


def test_head_works_for_static_files(client) -> None:
    assert client.head("/").status_code == 200


def test_no_directory_listing(client) -> None:
    r = client.get("/assets/")
    assert r.text == INDEX  # client-route fallback, never a listing
    assert "index-abc123.js" not in r.text


# --- /api is never the fallback ------------------------------------------------------

API_PATHS = [
    "/api",
    "/api/",
    "/api/nope",
    "/api/jobs/1/nope",
    "/%61pi/nope",
    "//api/nope",
    "///api/summary",
    "//api",
]


@pytest.mark.parametrize("path", API_PATHS)
def test_unknown_api_urls_are_json_404_never_html(client, path: str) -> None:
    r = client.get(BASE + path)
    assert_json_404(r)
    assert INDEX not in r.text


@pytest.mark.parametrize("path", API_PATHS)
def test_unknown_api_urls_head_is_404(client, path: str) -> None:
    assert client.head(BASE + path).status_code == 404


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_unknown_api_url_with_other_methods_is_404(client, method: str) -> None:
    assert_json_404(client.request(method, "/api/nope"))
    assert_json_404(client.request(method, BASE + "//api/nope"))


def test_api_routes_still_win(client) -> None:
    assert client.get("/api/summary").headers["content-type"].startswith("application/json")


def test_wrong_method_on_api_route_still_405(client) -> None:
    r = client.delete("/api/summary")
    assert r.status_code == 405 and r.json()["error"] == "method_not_allowed"


# --- Path traversal ----------------------------------------------------------------

TRAVERSALS = [
    "/../secret.txt",
    "/assets/../../secret.txt",
    "/%2e%2e/secret.txt",
    "/%2E%2E/%2E%2E/secret.txt",
    "/assets/%2e%2e/%2e%2e/secret.txt",
    "/..%2fsecret.txt",
    "/assets/..%2f..%2fsecret.txt",
    "/%2e%2e%2fsecret.txt",
    "/.env",
    "/assets/../.env",
    "/%2eenv",
    "/%00",
    "/index.html%00.js",
]


@pytest.mark.parametrize("path", TRAVERSALS)
def test_path_traversal_never_leaves_dist(client, path: str) -> None:
    r = client.get(BASE + path)
    assert "OUTSIDE DIST" not in r.text and "HIDDEN=1" not in r.text
    assert r.status_code in (200, 404)
    if r.status_code == 200:
        assert r.text == INDEX  # a harmless fallback, never another file


def test_symlink_escaping_dist_is_not_followed(client, dist: Path, tmp_path: Path) -> None:
    (dist / "link.txt").symlink_to(tmp_path / "secret.txt")
    r = client.get("/link.txt")
    assert "OUTSIDE DIST" not in r.text
    assert_json_404(r)


# --- Placeholder ---------------------------------------------------------------------

@pytest.fixture
def unbuilt(tmp_path: Path):
    return create_app(tmp_path / "web.db", web_dist=tmp_path / "missing")


def test_placeholder_when_not_built(unbuilt, local_client) -> None:
    client = local_client(unbuilt)
    for path in ("/", "/board/3"):
        r = client.get(path)
        assert r.status_code == 200 and "hasn't been built yet" in r.text
        assert r.headers["cache-control"] == "no-store"
    assert_json_404(client.get("/api/nope"))  # the API is unaffected


# --- Security headers --------------------------------------------------------------

# Written out here, not read from security.py: a header dropped from SECURITY_HEADERS
# must fail these tests rather than silently shrink what they expect.
REQUIRED_HEADERS = {
    "content-security-policy": (
        "default-src 'self'; base-uri 'none'; object-src 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
}


def assert_security_headers(response) -> None:
    for name, value in REQUIRED_HEADERS.items():
        assert response.headers.get(name) == value, (name, response.request.url)


def test_required_headers_match_the_policy() -> None:
    assert {k.lower(): v for k, v in SECURITY_HEADERS.items()} == REQUIRED_HEADERS


def test_csp_value() -> None:
    csp = SECURITY_HEADERS["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "http" not in csp and "*" not in csp  # no external sources at all


@pytest.mark.parametrize(
    "path",
    [
        "/api/summary",
        "/api/session",
        "/",
        "/board",
        "/assets/index-abc123.js",
        "/favicon.svg",
        "/api/nope",
        "/openapi.json",
    ],
)
def test_security_headers_on_every_kind_of_response(client, path: str) -> None:
    assert_security_headers(client.get(path))


def test_security_headers_on_placeholder(unbuilt, local_client) -> None:
    assert_security_headers(local_client(unbuilt).get("/"))


def test_security_headers_on_rejections(app, local_client) -> None:
    no_token = local_client(app, with_token=False)
    assert_security_headers(no_token.get("/", headers={"host": "evil.example"}))  # 400
    assert_security_headers(no_token.post("/api/jobs", json={}))  # 403


def test_security_headers_on_unexpected_500(app, local_client) -> None:
    @app.get("/api/_boom")
    def boom() -> None:
        raise RuntimeError("boom")

    r = local_client(app, raise_server_exceptions=False).get("/api/_boom")
    assert r.status_code == 500
    assert_security_headers(r)


def test_security_headers_are_not_duplicated(client) -> None:
    r = client.get("/")
    for name in SECURITY_HEADERS:
        assert len(r.headers.get_list(name)) == 1, name


# --- Host and token ------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/", "/board", "/assets/index-abc123.js", "/favicon.svg"])
def test_host_check_covers_static_files(client, path: str) -> None:
    r = client.get(path, headers={"host": "evil.example"})
    assert r.status_code == 400 and r.json()["error"] == "invalid_host"
    assert INDEX not in r.text and ASSET not in r.text


def test_token_never_in_served_files(app, client, unbuilt, local_client) -> None:
    for path in ("/", "/board", "/assets/index-abc123.js", "/favicon.svg"):
        assert app.state.token not in client.get(path).text
    assert unbuilt.state.token not in local_client(unbuilt).get("/").text


def test_token_only_comes_from_session(app, client) -> None:
    paths = ("/", "/board", "/api/summary", "/api/jobs", "/openapi.json", "/api/nope")
    leaking = [p for p in paths if app.state.token in client.get(p).text]
    assert leaking == []
    assert client.get("/api/session").json()["token"] == app.state.token
