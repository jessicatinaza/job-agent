"""Local-only protections for the API, as one ASGI middleware that runs before routing.

HTTP requests are checked in order:
1. Host: only 127.0.0.1:<port> or localhost:<port> (plus the Vite dev server in dev
   mode). Blocks DNS rebinding: a hostile site can point its own domain at 127.0.0.1,
   but the browser still sends that domain as the Host header.
2. Origin, on every method except GET and HEAD: if present, it must be one of the
   app's own origins. A missing Origin is allowed: browsers always send one on
   cross-site requests, and clients without one (curl, scripts) still need the token.
   "Origin: null" (sandboxed iframes, file:// pages) is present and mismatched.
3. Token, on every method except GET and HEAD: X-Job-Agent-Token must equal this
   launch's token. Another site can't read it (no CORS), and can't add a custom
   header without a CORS preflight, which this app never approves.

WebSocket connections are all refused: the app serves none, and browsers don't
apply CORS to WebSockets. Only "lifespan" (server startup/shutdown) passes through
unchecked; any other scope type is an error.

There is deliberately no CORS middleware. The token is never logged and never
accepted from a URL.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketClose

from .schemas import ErrorOut

TOKEN_HEADER = "X-Job-Agent-Token"
SAFE_METHODS = frozenset({"GET", "HEAD"})  # read-only; everything else needs Origin + token
VITE_DEV_PORT = 5173
LOCAL_NAMES = ("127.0.0.1", "localhost")
POLICY_VIOLATION = 1008  # WebSocket close code


def new_token() -> str:
    """A fresh per-launch token: 32 random bytes, URL-safe text (43 characters)."""
    return secrets.token_urlsafe(32)


def token_matches(provided: str | None, expected: str) -> bool:
    """Constant-time comparison. Bytes, because compare_digest only accepts ASCII str."""
    if provided is None:
        return False
    return secrets.compare_digest(provided.encode(), expected.encode())


@dataclass(frozen=True)
class LocalPolicy:
    hosts: frozenset[str]  # exact Host header values, e.g. "127.0.0.1:8765"
    origins: frozenset[str]  # exact Origin values, e.g. "http://127.0.0.1:8765"
    token: str

    @classmethod
    def for_port(cls, port: int, *, token: str, dev: bool = False) -> LocalPolicy:
        ports = (port, VITE_DEV_PORT) if dev else (port,)
        hosts = frozenset(f"{name}:{p}" for p in ports for name in LOCAL_NAMES)
        return cls(hosts=hosts, origins=frozenset(f"http://{h}" for h in hosts), token=token)


def rejection(status: int, error: str, message: str) -> JSONResponse:
    return JSONResponse(ErrorOut(error=error, message=message).model_dump(), status_code=status)


class LocalOnlyMiddleware:
    def __init__(self, app: ASGIApp, policy: LocalPolicy) -> None:
        self.app = app
        self.policy = policy

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope["type"]
        if kind == "lifespan":
            await self.app(scope, receive, send)
        elif kind == "websocket":
            await WebSocketClose(code=POLICY_VIOLATION)(scope, receive, send)
        elif kind == "http":
            response = self.check(scope["method"], Headers(scope=scope))
            if response is None:
                await self.app(scope, receive, send)
            else:
                await response(scope, receive, send)
        else:
            raise RuntimeError(f"Unsupported ASGI scope type: {kind!r}")

    def check(self, method: str, headers: Headers) -> JSONResponse | None:
        if headers.get("host") not in self.policy.hosts:
            message = "This server only answers on 127.0.0.1 or localhost."
            return rejection(400, "invalid_host", message)
        if method not in SAFE_METHODS:
            origin = headers.get("origin")
            if origin is not None and origin not in self.policy.origins:
                message = "Requests from other sites are not allowed."
                return rejection(403, "origin_not_allowed", message)
            if not token_matches(headers.get(TOKEN_HEADER), self.policy.token):
                message = f"Missing or invalid {TOKEN_HEADER} header. Reload the page."
                return rejection(403, "invalid_token", message)
        return None
