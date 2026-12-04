#!/usr/bin/env python3
"""Serve docs/site on http://127.0.0.1:4173/ (team guide at /team.html)."""
from __future__ import annotations

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "docs" / "site"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=4173)
    args = p.parse_args()
    handler = partial(SimpleHTTPRequestHandler, directory=str(SITE))
    httpd = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"Arena Lab docs: http://{args.host}:{args.port}/")
    print(f"Team guide:     http://{args.host}:{args.port}/team.html")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
