"""Serve a scratch build and a scratch database copy for the browser checks (see README.md).

    uv run --frozen --offline python web/scripts/browser-checks/serve.py \
        --db "$SCRATCH/browser-check.db" --dist "$SCRATCH/dist"

Binds 127.0.0.1 only, like `job-agent` itself: there is no host option and no dev mode.
The checks write to the database (moves, Undo, a seeded job), so before binding it refuses:
  - a database not named browser-check.db, or one that doesn't exist (it never creates one);
  - a database inside the repo's data/ folder, or the same file as data/jobs.db or
    data/demo.db reached through a link;
  - a build folder without index.html, or the repo's own web/dist.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import uvicorn

from job_agent.api.__main__ import HOST, port_number
from job_agent.api.app import DEFAULT_PORT, create_app
from job_agent.tracker.db import PROJECT_ROOT

DB_NAME = "browser-check.db"  # lib.mjs checks the same name through GET /api/session
DATA_DIR = PROJECT_ROOT / "data"
REAL_DBS = (DATA_DIR / "jobs.db", DATA_DIR / "demo.db")
REPO_DIST = PROJECT_ROOT / "web" / "dist"


def check_db(path: Path) -> Path:
    """The database copy to serve, or exit with the reason it is refused."""
    if path.name != DB_NAME:
        sys.exit(f"serve.py: refusing {path.name}: the database copy must be named {DB_NAME}")
    if not path.is_file():
        sys.exit(f"serve.py: no database at {path}; copy data/demo.db there first (see README.md)")
    resolved = path.resolve()  # follows links, so a link into data/ is caught below
    if resolved.is_relative_to(DATA_DIR.resolve()):
        sys.exit("serve.py: refusing a database inside data/; serve a copy from a scratch folder")
    for real in REAL_DBS:
        if real.exists() and resolved.samefile(real):  # also catches a hard link
            sys.exit(f"serve.py: refusing a link to data/{real.name}; serve a copy instead")
    return resolved


def check_dist(path: Path) -> Path:
    """The build folder to serve, or exit with the reason it is refused."""
    resolved = path.resolve()
    if resolved == REPO_DIST.resolve():
        sys.exit("serve.py: refusing web/dist; build to a scratch folder (see README.md)")
    if not (resolved / "index.html").is_file():
        sys.exit(f"serve.py: no index.html in {path}; run: npm run build -- --outDir <folder>")
    return resolved


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="serve.py", description="Serve a scratch copy of the app for the browser checks."
    )
    parser.add_argument(
        "--db", type=Path, required=True, help=f"a copy of data/demo.db named {DB_NAME}, outside data/"
    )
    parser.add_argument(
        "--dist", type=Path, required=True, help="a scratch build: npm run build -- --outDir <folder>"
    )
    parser.add_argument(
        "--port", type=port_number, default=DEFAULT_PORT,
        help=f"default {DEFAULT_PORT}; the checks read CHECK_PORT, so set both or neither",
    )
    args = parser.parse_args()
    db_path, dist = check_db(args.db), check_dist(args.dist)

    app = create_app(db_path, port=args.port, web_dist=dist)
    print(f"Browser checks: {db_path.name} at http://{HOST}:{args.port} (local only); Ctrl-C stops it", flush=True)
    uvicorn.run(app, host=HOST, port=args.port)


if __name__ == "__main__":
    main()
