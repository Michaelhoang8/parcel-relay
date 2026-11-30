from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

from .contract import Conflict, utc
from .identity import method
from .native import OwnedNative, free_port
from .proxy import AssociationProxy
from .source import Catalog
from .store import Store


def execute(root, ident, token, lost, gate=None):
    store, catalog = Store(root), Catalog()
    initial = store.snapshot(ident)
    frozen = method()
    if (
        initial["run"]["method"] != frozen
        or initial["run"]["source_id"] != catalog.source_id
    ):
        raise Conflict("Worker inputs do not match frozen source and method")
    run_dir = Path(root) / "runs" / ident
    receiver_dir = run_dir / "receiver"
    incoming = receiver_dir / "incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    outgoing = run_dir / "outgoing"
    outgoing.mkdir(exist_ok=True)
    receiver = None
    receiver_port = free_port()

    def cancelled():
        return lost.is_set() or bool(store.snapshot(ident)["run"]["cancel_requested"])

    def reconcile():
        files = sorted(incoming.iterdir())
        if len(files) > 60:
            raise Conflict("Receiver physical-file budget exceeded")
        classified = [
            (path.name, catalog.classify(path.read_bytes()))
            for path in files
            if path.is_file()
        ]
        store.reconcile(ident, token, classified)

    def start_receiver():
        owned = OwnedNative("receiver", receiver_dir, receiver_port)
        try:
            owned.wait_ready(receiver_port)
            process = json.loads((receiver_dir / "receiver-process.json").read_bytes())
            with store.transaction() as db:
                store.owned(db, ident, token)
                store.event(
                    db,
                    ident,
                    "receiver-started",
                    {**process, "address": "127.0.0.1", "at": utc()},
                )
            return owned
        except BaseException:
            owned.close()
            raise

    error = None
    try:
        reconcile()
        receiver = start_receiver()
        for item in catalog.items:
            if cancelled():
                break
            uid, number = item["sop_instance_uid"], item["instance_number"]
            before = store.snapshot(ident)
            if next(value for value in before["deliveries"] if value["uid"] == uid)[
                "acknowledged"
            ]:
                continue
            previous = [value for value in before["attempts"] if value["uid"] == uid]
            for local_attempt in range(min(3, 5 - len(previous))):
                if cancelled():
                    break
                scenario = initial["run"]["specification"]["scenario"]
                target = initial["run"]["specification"]["target"]
                fault = (
                    scenario
                    if number == target and not previous and local_attempt == 0
                    else "none"
                )
                attempt = store.begin_attempt(ident, token, uid, fault)
                attempt_dir = run_dir / "attempts" / attempt
                attempt_dir.mkdir(parents=True)
                source = outgoing / (attempt + ".dcm")
                source.write_bytes(
                    catalog.authored_conflict(uid)
                    if fault == "conflicting-pixels"
                    else catalog.raw[uid]
                )
                if fault == "receiver-offline":
                    receiver.close()
                    receiver = None
                    with store.transaction() as db:
                        store.owned(db, ident, token)
                        store.event(
                            db, ident, "authored-receiver-stop", {"target": number}
                        )
                proxy = AssociationProxy(receiver_port, drop=fault == "lost-response")
                sender = None
                try:
                    sender = OwnedNative("sender", attempt_dir, proxy.port, source)
                    native = sender.result(cancelled)
                finally:
                    if sender:
                        sender.close()
                    proxy.close()
                result = {
                    **native,
                    **proxy.result(),
                    "source_file_sha256": __import__("hashlib")
                    .sha256(source.read_bytes())
                    .hexdigest(),
                    "authored_fault": fault,
                }
                # CLI-only crash drill: actual C-STORE is finished and files exist,
                # but neither receipt reconciliation nor attempt acknowledgement
                # has committed. No HTTP hook exposes this gate.
                if (
                    gate is not None
                    and not Path(gate).exists()
                    and result["response_observed"]
                ):
                    Path(gate).write_text(
                        json.dumps(
                            {
                                "run": ident,
                                "attempt": attempt,
                                "worker_pid": os.getpid(),
                                "received_files": len(list(incoming.iterdir())),
                                "at": utc(),
                            }
                        ),
                        encoding="utf-8",
                    )
                    while not lost.wait(0.05):
                        pass
                    raise RuntimeError("Parent lost at controlled reconciliation gate")
                reconcile()
                state = store.end_attempt(ident, token, attempt, result)
                if receiver is None and not cancelled():
                    receiver = start_receiver()
                if state in ("acknowledged", "quarantined"):
                    break
                if lost.wait(0.15 * (local_attempt + 1)):
                    break
        if method() != frozen:
            raise Conflict("Method changed during execution")
    except BaseException as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        if receiver:
            receiver.close()
        try:
            reconcile()
            store.finish(ident, token, error)
        except Conflict:
            pass
    return error


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--run", required=True)
    parser.add_argument("--token", required=True)
    parser.add_argument("--gate", type=Path)
    args = parser.parse_args()
    lost = threading.Event()

    def watch():
        try:
            while os.read(sys.stdin.fileno(), 1):
                pass
        except OSError:
            pass
        lost.set()

    threading.Thread(target=watch, daemon=True).start()
    error = execute(args.workspace, args.run, args.token, lost, args.gate)
    print(json.dumps({"error": error}), flush=True)


if __name__ == "__main__":
    main()
