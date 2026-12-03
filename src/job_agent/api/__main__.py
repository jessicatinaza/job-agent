"""Run the app: `uv run job-agent [--port N] [--dev]`. Always binds 127.0.0.1.

Dev mode comes only from the explicit --dev flag (never an environment variable)
and is announced on startup.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

import uvicorn

from .app import DEFAULT_PORT, create_app
from .security import VITE_DEV_PORT

HOST = "127.0.0.1"  # loopback only; deliberately not configurable


def port_number(text: str) -> int:
    try:
        port = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a port number: {text!r}") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return port


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="job-agent", description="Run the job tracker locally.")
    parser.add_argument(
        "--port", type=port_number, default=DEFAULT_PORT, help=f"default {DEFAULT_PORT}"
    )
    parser.add_argument(
        "--dev",
        action="store_true",
        help=f"also accept the Vite dev server on port {VITE_DEV_PORT} (off by default)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    args = parse_args(argv)
    app = create_app(port=args.port, dev=args.dev)
    print(f"Job tracker: http://{HOST}:{args.port} (local only)", flush=True)
    if args.dev:
        print(
            "DEV MODE: also accepting the Vite dev server at "
            f"http://localhost:{VITE_DEV_PORT} and http://127.0.0.1:{VITE_DEV_PORT}",
            flush=True,  # before uvicorn's own startup lines, even when piped to a log
        )
    uvicorn.run(app, host=HOST, port=args.port)


if __name__ == "__main__":
    main()
