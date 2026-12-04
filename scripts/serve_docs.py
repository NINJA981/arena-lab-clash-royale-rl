#!/usr/bin/env python3
"""Serve the technical website on http://127.0.0.1:4173/.

  /                -> docs/site/index.html   (overview, policy, training, evaluation)
  /team.html       -> docs/site/team.html    (team engineering guide)
  /dashboard/      -> docs/dashboard/        (static mirror of the simulator dashboard)
  /reports/<file>  -> reports/<file>         (judge + engineering decks)

Standard library only; run from anywhere:  python scripts/serve_docs.py
"""
from __future__ import annotations

import argparse
import posixpath
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "docs" / "site"
MOUNTS = {"/reports/": ROOT / "reports", "/dashboard/": ROOT / "docs" / "dashboard"}


class DocsHandler(SimpleHTTPRequestHandler):
    def translate_path(self, path: str) -> str:
        clean = posixpath.normpath(unquote(urlsplit(path).path))
        for prefix, base in MOUNTS.items():
            if (clean + "/").startswith(prefix):
                rel = clean[len(prefix):].lstrip("/")
                target = (base / rel).resolve()
                if target == base.resolve() or base.resolve() in target.parents:
                    return str(target)
                return str(base)  # refuse to leave the mount
        return super().translate_path(path)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=4173)
    args = p.parse_args()
    handler = partial(DocsHandler, directory=str(SITE))
    httpd = ThreadingHTTPServer((args.host, args.port), handler)
    base = f"http://{args.host}:{args.port}"
    print(f"Technical docs:   {base}/")
    print(f"Team guide:       {base}/team.html")
    print(f"Static dashboard: {base}/dashboard/")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
