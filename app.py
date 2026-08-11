#!/usr/bin/env python3
"""Dependency-free local HTTP app for Edge Harvester."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from engine import scan_events
from kalshi import KalshiPublicClient, KalshiError
from store import Store


ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DATA = ROOT / "data"
STORE = Store(DATA / "edge_harvester.db")
CLIENT = KalshiPublicClient()
SCAN_LOCK = threading.Lock()
APP_STARTED = time.time()


class Handler(BaseHTTPRequestHandler):
    server_version = "EdgeHarvester/0.1"

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stdout.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def send_json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > 1_000_000:
            raise ValueError("Request too large")
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/api/status":
            latest = STORE.latest_scan()
            self.send_json({
                "ok": True,
                "mode": "paper_only",
                "live_orders_enabled": False,
                "feed": "Kalshi public production data",
                "uptime_seconds": int(time.time() - APP_STARTED),
                "latest_scan": {k: v for k, v in (latest or {}).items() if k != "opportunities"} if latest else None,
            })
            return
        if path == "/api/opportunities":
            latest = STORE.latest_scan()
            self.send_json({"scan": {k: v for k, v in (latest or {}).items() if k != "opportunities"} if latest else None, "opportunities": (latest or {}).get("opportunities", [])})
            return
        if path == "/api/paper/portfolio":
            self.send_json(STORE.portfolio())
            return
        self.serve_static(path)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            payload = self.read_json()
            if path == "/api/scan":
                if not SCAN_LOCK.acquire(blocking=False):
                    self.send_json({"error": "A scan is already running."}, HTTPStatus.CONFLICT)
                    return
                try:
                    pages = int(payload.get("pages", 2))
                    limit = int(payload.get("limit", 200))
                    events = CLIENT.get_open_events(pages=pages, limit=limit)
                    opportunities = scan_events(events)
                    meta = STORE.save_scan(events, opportunities)
                    self.send_json({"scan": meta, "opportunities": opportunities})
                finally:
                    SCAN_LOCK.release()
                return
            if path == "/api/paper/open":
                opportunity_id = str(payload.get("opportunity_id", ""))
                latest = STORE.latest_scan() or {}
                opportunity = next((item for item in latest.get("opportunities", []) if item.get("id") == opportunity_id), None)
                if not opportunity:
                    self.send_json({"error": "Opportunity not found in latest scan."}, HTTPStatus.NOT_FOUND)
                    return
                position = STORE.open_paper(opportunity, float(payload.get("stake", 5)))
                self.send_json({"position": position, "portfolio": STORE.portfolio()}, HTTPStatus.CREATED)
                return
            if path == "/api/paper/reset":
                STORE.reset_paper()
                self.send_json(STORE.portfolio())
                return
            self.send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except KalshiError as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.BAD_GATEWAY)
        except Exception as exc:  # keep the local terminal useful while avoiding tracebacks in responses
            self.log_error("Unhandled error: %r", exc)
            self.send_json({"error": "Unexpected local server error."}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def serve_static(self, path: str) -> None:
        relative = "index.html" if path in ("", "/") else path.lstrip("/")
        target = (STATIC / relative).resolve()
        if STATIC.resolve() not in target.parents and target != STATIC.resolve():
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        if not target.is_file():
            target = STATIC / "index.html" if "." not in relative else target
        if not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        body = target.read_bytes()
        mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", f"{mime}; charset=utf-8" if mime.startswith(("text/", "application/javascript")) else mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Edge Harvester local dashboard")
    parser.add_argument("--host", default=os.getenv("EDGE_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("EDGE_PORT", "8787")))
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Edge Harvester · paper-only · http://{args.host}:{args.port}")
    print("Live order placement is intentionally not implemented.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

