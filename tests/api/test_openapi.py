"""The committed web/openapi.json must match the API (regenerate when it doesn't)."""

from __future__ import annotations

import json
from pathlib import Path

from job_agent.api import openapi

REGENERATE = "uv run python -m job_agent.api.openapi"


def test_committed_schema_is_current() -> None:
    assert openapi.OUTPUT.is_file(), f"web/openapi.json is missing; run: {REGENERATE}"
    committed = openapi.OUTPUT.read_text(encoding="utf-8")
    assert committed == openapi.render_schema(), f"web/openapi.json is stale; run: {REGENERATE}"


def test_export_is_deterministic(tmp_path: Path) -> None:
    # Two separate apps (two different tokens) give byte-identical output.
    first, second = tmp_path / "a.json", tmp_path / "b.json"
    openapi.main(first)
    openapi.main(second)
    assert first.read_bytes() == second.read_bytes()
    text = first.read_text(encoding="utf-8")
    assert text.endswith("}\n") and not text.endswith("\n\n")
    canonical = json.dumps(json.loads(text), indent=2, sort_keys=True, ensure_ascii=False)
    assert text == canonical + "\n"


def test_export_opens_no_database() -> None:
    # The conftest guard makes db.default_db_path() raise if anything touches it.
    assert '"/api/summary"' in openapi.render_schema()


def test_static_fallback_not_in_schema() -> None:
    paths = json.loads(openapi.render_schema())["paths"]
    assert all(p.startswith("/api/") for p in paths)
