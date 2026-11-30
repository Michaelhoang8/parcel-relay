import http.client
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from relay.contract import Conflict
from relay.server import Handler, Server
from relay.service import Service, WorkspaceLock
from relay.source import Catalog
from relay.store import Store


class FakeService:
    """Only the queue worker is omitted; actual Store/Catalog/HTTP are exercised."""

    def __init__(self, root):
        self.catalog, self.store = Catalog(), Store(root)
        self.active = None

    def create(self, key, spec):
        return self.store.create(key, spec, self.catalog, {"id": "http-fixture"})


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.server = Server(("127.0.0.1", 0), Handler)
        self.server.service = FakeService(self.temp.name)
        self.thread = threading.Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}
        )
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def call(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=4
        )
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body).encode()
        connection.request(
            method,
            path,
            body=body,
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        response = connection.getresponse()
        result = response.status, dict(response.headers), response.read()
        connection.close()
        return result

    def test_actual_json_idempotency_origin_and_duplicate_field_rejection(self):
        value = {
            "request_key": "http-one",
            "specification": {
                "title": "HTTP fixture",
                "scenario": "clean",
                "target": 1,
            },
        }
        first = self.call("POST", "/api/runs", value)
        self.assertEqual(first[0], 201)
        self.assertEqual(self.call("POST", "/api/runs", value)[0], 200)
        self.assertEqual(
            self.call("POST", "/api/runs", value, {"Origin": "https://example.com"})[0],
            403,
        )
        self.assertEqual(
            self.call("POST", "/api/runs", b'{"request_key":"a","request_key":"b"}')[0],
            400,
        )
        self.assertEqual(self.call("POST", "/api/runs", {**value, "extra": 1})[0], 400)

    def test_actual_head_png_and_raw_pixel_contract(self):
        get = self.call("GET", "/api/images/4.png?width=1")
        head = self.call("HEAD", "/api/images/4.png?width=1")
        self.assertEqual(get[0], 200)
        self.assertEqual(get[1]["Content-Length"], head[1]["Content-Length"])
        self.assertEqual(head[2], b"")
        self.assertTrue(get[2].startswith(b"\x89PNG"))
        self.assertEqual(self.call("GET", "/api/sample/4?row=512&column=0")[0], 400)
        sample = self.call("GET", "/api/sample/4?row=0&column=0")
        self.assertEqual(json.loads(sample[2])["little_endian_bytes"], "00 00")

    def test_absolute_body_deadline_even_when_bytes_keep_arriving(self):
        connection = socket.create_connection(
            ("127.0.0.1", self.server.server_port), timeout=4
        )
        connection.sendall(
            f"POST /api/runs HTTP/1.1\r\nHost: 127.0.0.1:{self.server.server_port}\r\nContent-Length: 100\r\nContent-Type: application/json\r\n\r\n".encode()
        )
        stopped = threading.Event()

        def drip():
            while not stopped.wait(0.1):
                try:
                    connection.sendall(b" ")
                except OSError:
                    return

        worker = threading.Thread(target=drip)
        worker.start()
        start = time.monotonic()
        try:
            response = connection.recv(4096)
            self.assertIn(b"408", response.split(b"\r\n")[0])
            self.assertLess(time.monotonic() - start, 3)
        finally:
            stopped.set()
            worker.join()
            connection.close()

    def test_idle_and_dripped_headers_release_actual_admission_slots(self):
        idle = socket.create_connection(
            ("127.0.0.1", self.server.server_port), timeout=5
        )
        slow = socket.create_connection(
            ("127.0.0.1", self.server.server_port), timeout=5
        )
        slow.sendall(b"GET /api/runs HTTP/1.1\r\nX-Drip: ")
        stopped = threading.Event()

        def drip():
            while not stopped.wait(0.1):
                try:
                    slow.sendall(b"a")
                except OSError:
                    return

        worker = threading.Thread(target=drip)
        worker.start()
        start = time.monotonic()
        try:
            self.assertEqual(idle.recv(1), b"")
            self.assertEqual(slow.recv(1), b"")
            self.assertLess(time.monotonic() - start, 4)
            self.assertEqual(self.call("GET", "/api/runs")[0], 200)
        finally:
            stopped.set()
            worker.join()
            idle.close()
            slow.close()


class OwnershipTests(unittest.TestCase):
    def test_receiver_metadata_failure_closes_created_guardian(self):
        from relay.identity import method
        from relay.worker import execute

        closed = []

        class ControlledReceiver:
            def __init__(self, *args, **kwargs):
                pass

            def wait_ready(self, port):
                pass

            def close(self):
                closed.append(True)

        with tempfile.TemporaryDirectory() as root:
            store, catalog = Store(root), Catalog()
            ident, _ = store.create(
                "metadata-failure",
                {
                    "title": "Controlled metadata failure",
                    "scenario": "clean",
                    "target": 1,
                },
                catalog,
                method(),
            )
            _, token = store.claim(method())
            with patch("relay.worker.OwnedNative", ControlledReceiver):
                error = execute(root, ident, token, threading.Event())
            self.assertIn("FileNotFoundError", error)
            self.assertEqual(closed, [True])
            self.assertEqual(store.snapshot(ident)["run"]["state"], "needs_review")

    def test_actual_workspace_lock_rejects_second_owner_and_releases(self):
        with tempfile.TemporaryDirectory() as root:
            first = WorkspaceLock(root)
            try:
                with self.assertRaises(Conflict):
                    WorkspaceLock(root)
            finally:
                first.close()
            WorkspaceLock(root).close()

    def test_run_directory_failure_is_terminal_and_loop_continues(self):
        with tempfile.TemporaryDirectory() as root:
            original = Path.mkdir
            failures = []

            def fail_run_directory(path, *args, **kwargs):
                if path.parent.name == "runs":
                    failures.append(path.name)
                    raise OSError("Controlled run-directory failure")
                return original(path, *args, **kwargs)

            with patch.object(Path, "mkdir", fail_run_directory):
                service = Service(root)
                try:
                    identifiers = [
                        service.create(
                            f"failure-{i}",
                            {
                                "title": "Controlled setup failure",
                                "scenario": "clean",
                                "target": 1,
                            },
                        )[0]
                        for i in range(2)
                    ]
                    end = time.monotonic() + 3
                    while time.monotonic() < end and any(
                        service.store.snapshot(ident)["run"]["state"]
                        in ("queued", "running")
                        for ident in identifiers
                    ):
                        time.sleep(0.03)
                    self.assertEqual(len(failures), 2)
                    self.assertTrue(service.thread.is_alive())
                    for ident in identifiers:
                        snap = service.store.snapshot(ident)
                        self.assertEqual(snap["run"]["state"], "needs_review")
                        self.assertIn(
                            "Controlled run-directory failure",
                            snap["events"][-1]["detail"]["error"],
                        )
                finally:
                    service.close()


if __name__ == "__main__":
    unittest.main()
