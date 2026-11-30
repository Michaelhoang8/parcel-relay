from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from .contract import Conflict, Rejected
from .identity import method
from .legacy import Legacy
from .native import base_python, stop
from .source import Catalog, ROOT
from .store import Store


class WorkspaceLock:
    def __init__(self, root):
        Path(root).mkdir(parents=True, exist_ok=True)
        self.handle = (Path(root) / "owner.lock").open("a+b")
        self.handle.seek(0)
        self.handle.write(b"0")
        self.handle.flush()
        self.handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.handle.close()
            raise Conflict("This workspace already has a live owner") from exc

    def close(self):
        if not self.handle.closed:
            if os.name == "nt":
                import msvcrt

                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            self.handle.close()


class Service:
    def __init__(self, root, gate=None):
        self.root = Path(root).resolve()
        self.owner = WorkspaceLock(self.root)
        try:
            self.catalog, self.store = Catalog(), Store(self.root)
            self.legacy = Legacy(self.root / "legacy")
            self.frozen = method()
            self.store.recover()
        except BaseException:
            self.owner.close()
            raise
        self.gate = gate
        self.lock = threading.RLock()
        self.stopping = threading.Event()
        self.worker = None
        self.active = None
        self.thread = threading.Thread(target=self._loop, daemon=False)
        self.thread.start()

    def create(self, request_key, spec):
        with self.lock:
            if self.stopping.is_set():
                raise Conflict("Service is closing")
            return self.store.create(request_key, spec, self.catalog, method())

    def retry(self, ident):
        with self.lock:
            if self.stopping.is_set():
                raise Conflict("Service is closing")
            return self.store.retry(ident, method())

    def _loop(self):
        while not self.stopping.wait(0.08):
            claimed = self.store.claim(self.frozen)
            if not claimed:
                continue
            ident, token = claimed
            self.active = ident
            folder = self.root / "runs" / ident
            worker = None
            log = None
            try:
                folder.mkdir(parents=True, exist_ok=True)
                log = (folder / "worker.log").open("ab")
                command = [
                    base_python(),
                    "-m",
                    "relay.worker",
                    "--workspace",
                    str(self.root),
                    "--run",
                    ident,
                    "--token",
                    token,
                ]
                if self.gate is not None:
                    command += ["--gate", str(self.gate)]
                environment = os.environ.copy()
                environment["PYTHONPATH"] = os.pathsep.join(
                    str(Path(value).resolve())
                    for value in sys.path
                    if value and Path(value).is_dir()
                )
                worker = subprocess.Popen(
                    command,
                    cwd=ROOT,
                    env=environment,
                    stdin=subprocess.PIPE,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
                self.worker = worker
                start = time.monotonic()
                while worker.poll() is None:
                    if self.stopping.wait(0.04) or time.monotonic() - start > 150:
                        worker.stdin.close()
                        try:
                            worker.wait(timeout=8)
                        except subprocess.TimeoutExpired:
                            stop(worker)
                        break
                if self.store.snapshot(ident)["run"]["state"] == "running":
                    self.store.finish(
                        ident, token, "Owned worker exited without a terminal receipt"
                    )
            except BaseException as exc:
                try:
                    self.store.finish(ident, token, str(exc))
                except Conflict:
                    pass
            finally:
                if worker is not None:
                    if worker.stdin and not worker.stdin.closed:
                        worker.stdin.close()
                    if worker.poll() is None:
                        stop(worker)
                if log is not None:
                    log.close()
                self.worker, self.active = None, None

    def export(self, ident):
        snapshot = self.store.snapshot(ident)
        if snapshot["run"]["state"] in ("queued", "running"):
            raise Conflict("Wait for a stable terminal state before exporting")
        # Recheck received bytes against the durable receipt before export.
        from .contract import sha

        incoming = self.root / "runs" / ident / "receiver" / "incoming"
        for receipt in snapshot["receipts"]:
            raw = (incoming / receipt["file"]).read_bytes()
            if sha(raw) != receipt["detail"]["sha256"]:
                raise Conflict("Received file changed after reconciliation")
        return {
            **snapshot,
            "source": self.catalog.manifest,
            "source_items": self.catalog.items,
            "scope": "Real public physical-phantom DICOM objects; authored loopback failure scenarios. Native C-STORE acknowledgement and application acceptance are separate facts.",
        }

    def close(self):
        with self.lock:
            self.stopping.set()
        self.thread.join(timeout=20)
        if self.thread.is_alive():
            raise RuntimeError(
                "Owned worker cleanup has not completed; workspace ownership retained"
            )
        self.owner.close()
