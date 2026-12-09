#!/usr/bin/env python3
"""Minimal local static preview server (Python stdlib only)."""

from __future__ import annotations

import argparse
import functools
import http.server
import webbrowser
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="Serve Daily Signal web page locally.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--open", action="store_true", help="Open browser automatically.")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))

    with http.server.ThreadingHTTPServer((args.host, args.port), handler) as httpd:
        url = f"http://{args.host}:{args.port}"
        print(f"[serve] Daily Signal running at {url}  (Press Ctrl+C to stop)")
        if args.open:
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n[serve] Stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
