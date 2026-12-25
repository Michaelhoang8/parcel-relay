from __future__ import annotations

import argparse
import csv
import io
import json
import mimetypes
import re
import socket
import sqlite3
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .contract import Conflict, Rejected, canonical, decode
from .service import Service
from .source import ROOT

SAME_ORIGIN = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
# The light box page is one closed file: its own script, fonts and pictures, and no way to talk to anything.
ONE_FILE = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; font-src data:; img-src data:; base-uri 'none'; frame-ancestors 'none'"


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 8

    def __init__(self, *args, **kwargs):
        self.slots = threading.BoundedSemaphore(16)
        super().__init__(*args, **kwargs)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            request.close()
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        self.request.settimeout(2)
        super().setup()
        self.headers_complete = threading.Event()

        def expire_headers():
            if not self.headers_complete.is_set():
                try:
                    self.request.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

        self.header_timer = threading.Timer(3, expire_headers)
        self.header_timer.daemon = True
        self.header_timer.start()

    def finish(self):
        self.header_timer.cancel()
        super().finish()

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except (ConnectionError, OSError):
            # Header-deadline shutdown and ordinary peer disconnects are bounded
            # transport outcomes, not application faults or retryable work.
            self.close_connection = True

    def log_message(self, *args):
        pass

    def reply(self, status, value, mime="application/json", filename=None, policy=SAME_ORIGIN):
        body = value if isinstance(value, bytes) else canonical(value)
        self.send_response(status)
        self.send_header(
            "Content-Type",
            mime
            + (
                "; charset=utf-8"
                if mime.startswith("text/") or mime == "application/json"
                else ""
            ),
        )
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            policy,
        )
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Connection", "close")
        if filename:
            self.send_header(
                "Content-Disposition", f'attachment; filename="{filename}"'
            )
        self.end_headers()
        self.close_connection = True
        if self.command != "HEAD":
            self.wfile.write(body)

    def body(self):
        lengths = self.headers.get_all("Content-Length", [])
        if (
            self.headers.get_all("Transfer-Encoding")
            or len(lengths) != 1
            or not re.fullmatch(r"[0-9]{1,5}", lengths[0])
            or not 1 <= int(lengths[0]) <= 8192
        ):
            raise Rejected("Provide exactly one Content-Length from 1 to 8192 bytes")
        if (
            len(self.headers.get_all("Content-Type", [])) != 1
            or self.headers.get_content_type() != "application/json"
        ):
            raise Rejected("Use application/json")
        remaining, chunks = int(lengths[0]), []
        deadline = time.monotonic() + 2
        while remaining:
            budget = deadline - time.monotonic()
            if budget <= 0:
                raise TimeoutError("Body deadline exceeded")
            self.connection.settimeout(budget)
            data = self.rfile.read1(remaining)
            if not data:
                raise Rejected("Incomplete body")
            chunks.append(data)
            remaining -= len(data)
        return decode(b"".join(chunks))

    def handle_request(self):
        self.headers_complete.set()
        self.header_timer.cancel()
        self.connection.settimeout(3)
        try:
            hosts = self.headers.get_all("Host", [])
            allowed = {
                f"127.0.0.1:{self.server.server_port}",
                f"localhost:{self.server.server_port}",
            }
            if len(hosts) != 1 or hosts[0] not in allowed:
                return self.reply(
                    400, {"error": "Use this loopback server's exact Host and port"}
                )
            parsed = urlsplit(self.path)
            if parsed.scheme or parsed.netloc or len(self.path) > 2048:
                raise Rejected("Invalid request target")
            path = parsed.path
            query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
            if any(len(values) != 1 for values in query.values()):
                raise Rejected("Repeated query fields are not accepted")
            service = self.server.service
            run_match = re.fullmatch(
                r"/api/runs/([0-9a-f]{32})(?:/(export|reconciliation.csv|review|resume|cancel))?",
                path,
            )
            if self.command in ("GET", "HEAD"):
                if path == "/api/legacy/state":
                    return self.reply(200, service.legacy.engine.snapshot())
                if path.startswith("/legacy/"):
                    asset = service.legacy.asset(path)
                    if asset is not None:
                        return self.reply(200, asset[0], asset[1])
                if path == "/api/source":
                    if query:
                        raise Rejected("Unexpected query")
                    return self.reply(
                        200,
                        {
                            "manifest": service.catalog.manifest,
                            "items": service.catalog.items,
                            "source_id": service.catalog.source_id,
                        },
                    )
                if path == "/api/runs":
                    return self.reply(
                        200, {"runs": service.store.list(), "active": service.active}
                    )
                image = re.fullmatch(r"/api/images/([1-9]|1[0-2])\.png", path)
                if image:
                    if not set(query) <= {"center", "width", "thumbnail"}:
                        raise Rejected("Unexpected image query")
                    return self.reply(
                        200,
                        service.catalog.image(
                            int(image[1]),
                            query.get("center", [None])[0],
                            query.get("width", [None])[0],
                            query.get("thumbnail", ["0"])[0] == "1",
                        ),
                        "image/png",
                    )
                sample = re.fullmatch(r"/api/sample/([1-9]|1[0-2])", path)
                if sample:
                    if set(query) != {"row", "column"}:
                        raise Rejected("Expected row and column")
                    return self.reply(
                        200,
                        service.catalog.sample(
                            int(sample[1]),
                            int(query["row"][0]),
                            int(query["column"][0]),
                        ),
                    )
                if run_match:
                    ident, action = run_match.groups()
                    if query:
                        raise Rejected("Unexpected query")
                    if action is None:
                        return self.reply(200, service.store.snapshot(ident))
                    if action == "export":
                        return self.reply(
                            200,
                            service.export(ident),
                            filename=f"parcel-relay-{ident}.json",
                        )
                    if action == "reconciliation.csv":
                        rows = service.store.snapshot(ident)["reconciliation"]
                        output = io.StringIO(newline="")
                        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
                        writer.writeheader()
                        writer.writerows(rows)
                        return self.reply(
                            200,
                            output.getvalue().encode(),
                            "text/csv",
                            f"parcel-reconciliation-{ident}.csv",
                        )
                if path == "/sources/NOTICE.md":
                    return self.reply(
                        200, (ROOT / "sources" / "NOTICE.md").read_bytes(), "text/plain"
                    )
                static = {
                    "/": "index.html",
                    "/app.js": "app.js",
                    "/style.css": "style.css",
                    "/chevron.svg": "chevron.svg",
                }
                if path in static:
                    filename = static[path]
                    mime = {
                        "index.html": "text/html",
                        "app.js": "text/javascript",
                        "style.css": "text/css",
                        "chevron.svg": "image/svg+xml",
                    }[filename]
                    return self.reply(200, (ROOT / "web" / filename).read_bytes(), mime)
                if path in ("/fonts/Grandstander.woff2", "/fonts/Figtree.woff2"):
                    font = ROOT / "films/page" / path.rsplit("/", 1)[1]
                    return self.reply(200, font.read_bytes(), "font/woff2")
                if path == "/films/":
                    page = (ROOT / "films/index.html").read_bytes()
                    return self.reply(200, page, "text/html", policy=ONE_FILE)
                return self.reply(404, {"error": "Not found"})
            if self.command != "POST":
                return self.reply(405, {"error": "Method not allowed"})
            origins = self.headers.get_all("Origin", [])
            if (
                len(origins) > 1
                or origins
                and origins[0] not in {"http://" + host for host in allowed}
            ):
                return self.reply(403, {"error": "Cross-origin mutation rejected"})
            if query:
                raise Rejected("Unexpected query")
            value = self.body()
            if path.startswith("/api/legacy/"):
                return self.reply(200, service.legacy.mutate(path, value))
            if path == "/api/runs":
                if not isinstance(value, dict) or set(value) != {
                    "request_key",
                    "specification",
                }:
                    raise Rejected("Expected request_key and specification")
                ident, replayed = service.create(
                    value["request_key"], value["specification"]
                )
                return self.reply(
                    200 if replayed else 201, {"id": ident, "replayed": replayed}
                )
            if run_match:
                ident, action = run_match.groups()
                if action == "review":
                    return self.reply(
                        200, {"revision": service.store.save_review(ident, value)}
                    )
                if value != {}:
                    raise Rejected("Expected an empty object")
                if action == "resume":
                    service.retry(ident)
                    return self.reply(200, {"state": "queued"})
                if action == "cancel":
                    service.store.cancel(ident)
                    return self.reply(200, {"requested": True})
            return self.reply(404, {"error": "Not found"})
        except Conflict as exc:
            self.reply(409, {"error": str(exc)})
        except (Rejected, ValueError, TypeError, RecursionError) as exc:
            self.reply(400, {"error": str(exc)})
        except (TimeoutError, socket.timeout):
            self.reply(408, {"error": "Request body deadline exceeded"})
        except sqlite3.OperationalError:
            self.reply(503, {"error": "Database busy; retry shortly"})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.reply(
                500,
                {"error": "Internal operation failed; inspect the owned workspace log"},
            )

    do_GET = handle_request
    do_HEAD = handle_request
    do_POST = handle_request
    do_PUT = handle_request
    do_DELETE = handle_request
    do_OPTIONS = handle_request


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, default=ROOT / ".runtime" / "demo")
    parser.add_argument("--port", type=int, default=8921)
    parser.add_argument(
        "--gate-after-store",
        type=Path,
        help="CLI-only controlled crash drill; never exposed over HTTP",
    )
    args = parser.parse_args()
    service = Service(args.workspace, args.gate_after_store)
    try:
        server = Server(("127.0.0.1", args.port), Handler)
        server.service = service
        print(
            json.dumps(
                {
                    "url": f"http://127.0.0.1:{server.server_port}",
                    "pid": __import__("os").getpid(),
                }
            ),
            flush=True,
        )
        try:
            server.serve_forever(poll_interval=0.1)
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    finally:
        service.close()


if __name__ == "__main__":
    main()
