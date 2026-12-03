"""Serve the built front end (web/dist) after the API routes.

- GET/HEAD only, and never for paths whose first non-empty segment is "api": the
  route's path pattern excludes them, so unknown /api URLs keep the JSON 404 (and
  wrong methods on API routes keep their 405), for every HTTP method.
- Existing files inside web/dist are served as-is (no templating, so the session
  token can never appear in a served file). Paths without a file extension fall
  back to index.html (client-side routes); a missing file *with* an extension
  is a JSON 404, so broken asset links fail loudly.
- Path traversal: the resolved file must stay inside web/dist; ".." escapes,
  symlink escapes, dot-segments (".env") and null bytes are 404s. Directories
  are never listed.
- Caching: index.html (and the placeholder) "no-store"; files under assets/
  (Vite's content-hashed names) are immutable for a year; anything else "no-cache".
- Until the front end is built, "/" and client routes show a placeholder page.

The Host check and security headers in security.py run before routing, so they
cover these files too.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from starlette.convertors import Convertor, register_url_convertor
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import FileResponse, HTMLResponse, Response

from job_agent.tracker.db import PROJECT_ROOT

DEFAULT_WEB_DIST = PROJECT_ROOT / "web" / "dist"

NO_STORE = "no-store"
REVALIDATE = "no-cache"
IMMUTABLE = "public, max-age=31536000, immutable"

PLACEHOLDER_HTML = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Job tracker</title></head>
<body>
<h1>The front end hasn't been built yet</h1>
<p>The API is running under <code>/api</code>. To build the interface:</p>
<pre>cd web
npm install
npm run build</pre>
<p>Then reload this page.</p>
</body>
</html>
"""


class NonApiPath(Convertor):
    """Matches any path whose first non-empty segment isn't "api".

    "/api/...", "//api/...", "///api" are all API territory: an exact API route or a
    JSON 404, never the HTML fallback. Repeated slashes are not normalized, so
    "//api/summary" is a 404 rather than the summary (routing stays exact).
    """

    regex = r"(?!/*api(?:/|$)).*"

    def convert(self, value: str) -> str:
        return value

    def to_string(self, value: str) -> str:
        return value


register_url_convertor("non_api_path", NonApiPath())


def not_found() -> StarletteHTTPException:
    return StarletteHTTPException(status_code=404, detail="Not Found")  # -> route_not_found JSON


def resolve_inside(root: Path, relative: str) -> Path | None:
    """The file `relative` names inside `root`, or None if it would escape or is hidden."""
    parts = [p for p in relative.split("/") if p]
    if any(p.startswith(".") for p in parts):  # "..", ".env", ".git": never served
        return None
    try:
        root = root.resolve()
        target = root.joinpath(*parts).resolve()
    except (OSError, ValueError):  # e.g. an embedded null byte
        return None
    return target if target == root or root in target.parents else None


def cache_header(root: Path, file: Path) -> str:
    relative = file.relative_to(root.resolve())
    if relative.parts[:1] == ("assets",):
        return IMMUTABLE
    return NO_STORE if relative.name == "index.html" else REVALIDATE


def serve_web(request: Request, path: str) -> Response:
    dist: Path | None = request.app.state.web_dist
    index = dist / "index.html" if dist else None
    if index is None or not index.is_file():
        return HTMLResponse(PLACEHOLDER_HTML, headers={"Cache-Control": NO_STORE})

    target = resolve_inside(dist, path)
    if target is None:
        raise not_found()
    if target.is_file():
        return FileResponse(target, headers={"Cache-Control": cache_header(dist, target)})
    if "." in Path(path).name:  # looks like a file that doesn't exist
        raise not_found()
    return FileResponse(index, headers={"Cache-Control": NO_STORE})  # client-side route


def add_web_routes(app: FastAPI) -> None:
    """Register last, after the API routes."""
    app.add_api_route(
        "/{path:non_api_path}", serve_web, methods=["GET", "HEAD"], include_in_schema=False
    )
