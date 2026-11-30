"""Owned DCMTK child execution; no user-supplied destinations or native flags."""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from .contract import Rejected, sha
from .source import ROOT


def executable(name):
    suffix = ".exe" if os.name == "nt" else ""
    path = ROOT / ".runtime" / "native-build" / "bin" / (name + suffix)
    if not path.is_file():
        raise Rejected("DCMTK is not built; run scripts/bootstrap.py")
    return path


def binary_identity():
    return {
        name: sha(executable(name).read_bytes())
        for name in ("storescp", "storescu", "dcmdump")
    }


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def base_python():
    # Avoid Windows virtualenv redirector ownership; use the base executable only
    # for this stdlib guardian. Its package imports must remain stdlib-only.
    return getattr(sys, "_base_executable", sys.executable)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)


class OwnedNative:
    def __init__(self, mode, directory, port, source=None):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        command = [
            base_python(),
            str(ROOT / "relay" / "guardian.py"),
            "--mode",
            mode,
            "--binary",
            str(executable("storescp" if mode == "receiver" else "storescu")),
            "--directory",
            str(self.directory),
            "--port",
            str(port),
        ]
        if source is not None:
            command += ["--source", str(Path(source).resolve())]
        self.child = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=ROOT,
        )
        self.started = time.monotonic()

    def wait_ready(self, port):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            if self.child.poll() is not None:
                raise RuntimeError("Owned receiver exited before listening")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                    return
            except OSError:
                time.sleep(0.03)
        raise RuntimeError("Receiver did not listen within five seconds")

    def result(self, cancelled):
        while self.child.poll() is None:
            if cancelled() or time.monotonic() - self.started > 16:
                self.close()
                return {"returncode": -1, "reason": "cancelled or guardian deadline"}
            time.sleep(0.02)
        data = self.child.stdout.read(65537)
        if len(data) > 65536:
            raise RuntimeError("Guardian result exceeds bound")
        try:
            return json.loads(data)
        except (ValueError, UnicodeError) as exc:
            raise RuntimeError("Guardian did not return a bounded result") from exc
        finally:
            self.close()

    def close(self):
        if self.child.stdin and not self.child.stdin.closed:
            self.child.stdin.close()
        try:
            self.child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            stop(self.child)
        if self.child.stdout and not self.child.stdout.closed:
            self.child.stdout.close()
