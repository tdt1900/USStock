#!/usr/bin/env python3
"""Thin CLI entrypoint to run USStock FastAPI Web Portal."""

from __future__ import annotations

import argparse
import sys

import uvicorn

from usstock.portal import auth
from usstock.portal.app import create_app

app = create_app()


def main() -> None:
    parser = argparse.ArgumentParser(description="USStock Web Portal (FastAPI + Uvicorn)")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8766, help="Bind port (default: 8766)")
    parser.add_argument("--insecure-no-token", action="store_true", help="Allow non-loopback bind without token")
    args = parser.parse_args()

    if args.host not in ("127.0.0.1", "localhost", "::1") and not auth.expected_token() and not args.insecure_no_token:
        print("[ERROR] Refusing to bind non-loopback host without USSTOCK_PORTAL_TOKEN.", file=sys.stderr)
        sys.exit(2)

    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
