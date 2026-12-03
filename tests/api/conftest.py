"""Shared fixtures for API tests: clients use an allowed Host, and POSTs carry the token.

Provided as fixtures (not importable helpers) because tests/ is not a package:
pytest injects fixtures by name, with no import between test files.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE_URL = "http://127.0.0.1:8765"  # an allowed Host for the default port
TOKEN_HEADER = "X-Job-Agent-Token"


def make_local_client(app: FastAPI, *, with_token: bool = True, **kwargs) -> TestClient:
    """A TestClient on an allowed host. With `with_token`, it fetches the token from
    /api/session and sends it on every request, as the front end will."""
    client = TestClient(app, base_url=BASE_URL, **kwargs)
    if with_token:
        client.headers[TOKEN_HEADER] = client.get("/api/session").json()["token"]
    return client


@pytest.fixture
def local_client() -> Callable[..., TestClient]:
    """Usage: local_client(app), local_client(app, with_token=False), plus TestClient kwargs."""
    return make_local_client
