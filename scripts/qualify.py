"""Actual local DCMTK scenarios and controlled process-kill recovery.

Creates only a fresh, explicitly named workspace. Never targets an existing
service, receiver, personal file or remote DICOM endpoint.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from relay.contract import canonical, utc
from relay.identity import method
from relay.native import base_python
from relay.service import Service
from relay.store import Store
from seed_demo import wait


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def retain(service, ident, output, name):
    exported = service.export(ident)
    destination = output / (name + ".json")
    write(destination, exported)
    folder = service.root / "runs" / ident
    archive = output / (name + "-received.zip")
    with zipfile.ZipFile(
        archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as bundle:
        for receipt in exported["receipts"]:
            filename = receipt["file"]
            info = zipfile.ZipInfo(filename, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(
                info, (folder / "receiver" / "incoming" / filename).read_bytes()
            )
    logs = output / (name + "-native-logs.zip")
    with zipfile.ZipFile(logs, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for file in sorted(folder.rglob("*.log")):
            bundle.writestr(file.relative_to(folder).as_posix(), file.read_bytes())
    return {
        "name": name,
        "run_id": ident,
        "state": exported["run"]["state"],
        "attempts": len(exported["attempts"]),
        "physical_receipts": len(exported["receipts"]),
        "accepted": sum(bool(row["accepted_file"]) for row in exported["deliveries"]),
        "acknowledged": sum(row["acknowledged"] for row in exported["deliveries"]),
        "files": {
            destination.name: digest(destination),
            archive.name: digest(archive),
            logs.name: digest(logs),
        },
    }


def http(base, path, body=None):
    request = urllib.request.Request(
        base + path,
        data=None if body is None else canonical(body),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read())


def port_closed(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.15):
            return False
    except OSError:
        return True


def process_exited(pid):
    if os.name == "nt":
        import ctypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.GetExitCodeProcess.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_ulong),
        ]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return True
        try:
            code = ctypes.c_ulong()
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                raise RuntimeError("Could not inspect owned process exit")
            return code.value != 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        # A reparented zombie has exited; no workload remains.
        stat = Path(f"/proc/{pid}/stat")
        return stat.exists() and stat.read_text().split(") ", 1)[1].startswith("Z ")
    except ProcessLookupError:
        return True


def recovery(workspace, output):
    gate = workspace / "controlled-native-receipt.json"
    root = workspace / "crash-workspace"
    log = (workspace / "crash-owner.log").open("wb")
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        str(Path(value).resolve())
        for value in sys.path
        if value and Path(value).is_dir()
    )
    command = [
        base_python(),
        "-m",
        "relay.server",
        "--workspace",
        str(root),
        "--port",
        "0",
        "--gate-after-store",
        str(gate),
    ]
    owner = subprocess.Popen(
        command,
        cwd=ROOT,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=log,
    )
    worker_pid = None
    receiver = None
    try:
        # Read through a bounded helper thread so failed startup cannot hang CI.
        import queue
        import threading

        ready = queue.Queue()

        def reader():
            ready.put(owner.stdout.readline(4096))

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        start = json.loads(ready.get(timeout=10))
        base = start["url"]
        created = http(
            base,
            "/api/runs",
            {
                "request_key": "controlled-process-kill",
                "specification": {
                    "title": "Process kill after native store",
                    "scenario": "clean",
                    "target": 4,
                },
            },
        )
        ident = created["id"]
        deadline = time.monotonic() + 15
        while not gate.exists() and time.monotonic() < deadline:
            if owner.poll() is not None:
                raise RuntimeError("Controlled owner exited before gate")
            time.sleep(0.03)
        marker = json.loads(gate.read_bytes())
        if marker["run"] != ident or marker["received_files"] != 1:
            raise AssertionError("Unexpected controlled gate")
        worker_pid = marker["worker_pid"]
        before = http(base, f"/api/runs/{ident}")
        assert (
            before["run"]["state"] == "running"
            and len(before["attempts"]) == 1
            and before["receipts"] == []
        )
        receiver = json.loads(
            (root / "runs" / ident / "receiver" / "receiver-process.json").read_bytes()
        )
        # These are exact fresh PIDs from this private, gated run. The worker
        # cannot normally exit while held at the gate before its owner is killed.
        killed_at = utc()
        os.kill(worker_pid, signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
        owner.kill()
        owner.wait(timeout=5)
        stopped = time.monotonic() + 8
        while time.monotonic() < stopped and (
            not port_closed(receiver["port"]) or not process_exited(receiver["pid"])
        ):
            time.sleep(0.04)
        assert port_closed(receiver["port"]), (
            "Native receiver still listens after parent EOF"
        )
        assert process_exited(receiver["pid"]), "Owned native receiver has not exited"
        restored = Service(root)
        try:
            recovered = restored.store.snapshot(ident)
            assert recovered["run"]["state"] in ("interrupted", "needs_review")
            assert (
                not recovered["receipts"]
                and recovered["attempts"][0]["state"] == "unknown"
            )
            restored.retry(ident)
            final = wait(restored, ident)
            assert final["run"]["state"] == "completed"
            assert len(final["receipts"]) == 13 and len(final["attempts"]) == 13
            assert (
                sum(row["classification"] == "duplicate" for row in final["receipts"])
                == 1
            )
            retained = retain(restored, ident, output, "process-kill-recovery")
        finally:
            restored.close()
        return {
            "gate": marker,
            "killed_at": killed_at,
            "owner_pid": start["pid"],
            "worker_pid": worker_pid,
            "native_receiver": receiver,
            "receiver_port_closed": True,
            "native_receiver_exited": True,
            "prekill_database_receipts": 0,
            "prekill_physical_files": 1,
            "restart_state": recovered["run"]["state"],
            "final": retained,
            "limits": "Controlled abrupt process termination after native C-STORE and before application reconciliation. This is not power-loss, filesystem fsync or clinical-system testing.",
        }
    finally:
        if owner.poll() is None:
            owner.kill()
            owner.wait(timeout=5)
        if owner.stdout:
            owner.stdout.close()
        log.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "evidence" / "qualification"
    )
    args = parser.parse_args()
    workspace = args.workspace.resolve()
    if workspace.exists() and any(workspace.iterdir()):
        raise SystemExit(
            "Use a fresh qualification workspace; existing files are never removed"
        )
    workspace.mkdir(parents=True, exist_ok=True)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    service = Service(workspace / "scenarios")
    cases = []
    try:
        for scenario in (
            "clean",
            "lost-response",
            "receiver-offline",
            "conflicting-pixels",
        ):
            ident, _ = service.create(
                scenario,
                {
                    "title": "Qualification / " + scenario,
                    "scenario": scenario,
                    "target": 4,
                },
            )
            snapshot = wait(service, ident)
            expected = (
                "needs_review" if scenario == "conflicting-pixels" else "completed"
            )
            assert snapshot["run"]["state"] == expected, snapshot["events"][-1]
            cases.append(retain(service, ident, output, scenario))
            if scenario == "lost-response":
                assert len(snapshot["receipts"]) == 13
                assert [
                    row["state"]
                    for row in snapshot["attempts"]
                    if row["uid"] == service.catalog.items[3]["sop_instance_uid"]
                ] == ["unknown", "acknowledged"]
            if scenario == "receiver-offline":
                assert (
                    len(snapshot["receipts"]) == 12 and len(snapshot["attempts"]) == 13
                )
            if scenario == "conflicting-pixels":
                assert (
                    sum(
                        row["classification"] == "quarantined"
                        for row in snapshot["receipts"]
                    )
                    == 1
                )
                assert (
                    sum(bool(row["accepted_file"]) for row in snapshot["deliveries"])
                    == 11
                )
                service.store.save_review(
                    ident,
                    {
                        "revision": 0,
                        "classification": "explained",
                        "note": "The authored fixture changed one pixel while retaining the original SOP Instance UID. The object was quarantined; resend the pinned original.",
                    },
                )
                service.retry(ident)
                final = wait(service, ident)
                assert final["run"]["state"] == "completed"
                cases.append(retain(service, ident, output, "conflict-resolved"))
        ident, _ = service.create(
            "cancellation",
            {"title": "Qualification / cancellation", "scenario": "clean", "target": 4},
        )
        deadline = time.monotonic() + 8
        while (
            not service.store.snapshot(ident)["attempts"]
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        service.store.cancel(ident)
        cancelled = wait(service, ident)
        assert cancelled["run"]["state"] == "cancelled"
        assert all(row["state"] != "running" for row in cancelled["attempts"])
        cases.append(retain(service, ident, output, "cancelled"))
    finally:
        service.close()
    drill = recovery(workspace, output)
    report = {
        "schema": 1,
        "executed_at": utc(),
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "method": method(),
        "cases": cases,
        "process_kill": drill,
        "pass": True,
    }
    write(output / "qualification.json", report)
    print(
        json.dumps(
            {
                "pass": True,
                "scenarios": len(cases),
                "process_kill_recovered": True,
                "output": str(output),
            }
        )
    )


if __name__ == "__main__":
    main()
