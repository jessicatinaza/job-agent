"""Export the API's OpenAPI schema to web/openapi.json (the front end's type source).

Regenerate after any API change:   uv run python -m job_agent.api.openapi

Deterministic: sorted keys, 2-space indent, UTF-8, trailing newline. Building the
app opens no database (create_app resolves the path per request), and the schema
contains no per-launch values such as the token. A test fails if the committed
file is stale.
"""

from __future__ import annotations

import json
from pathlib import Path

from job_agent.tracker.db import PROJECT_ROOT

from .app import create_app

OUTPUT = PROJECT_ROOT / "web" / "openapi.json"


def render_schema() -> str:
    schema = create_app(web_dist=None).openapi()
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(output: Path = OUTPUT) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_schema(), encoding="utf-8")
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()
