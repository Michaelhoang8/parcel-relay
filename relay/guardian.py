"""Stdlib-only parent-EOF guardian for one native DCMTK process."""

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("receiver", "sender"), required=True)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--source", type=Path)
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
    args.directory.mkdir(parents=True, exist_ok=True)
    if args.mode == "receiver":
        command = [
            str(args.binary),
            "-v",
            "-aet",
            "PARCEL_SCP",
            "-od",
            str(args.directory / "incoming"),
            "+uf",
            "+B",
            "-ts",
            "3",
            "-ta",
            "3",
            "-td",
            "3",
            str(args.port),
        ]
        (args.directory / "incoming").mkdir(exist_ok=True)
    else:
        command = [
            str(args.binary),
            "-v",
            "-aet",
            "PARCEL_SCU",
            "-aec",
            "PARCEL_SCP",
            "-to",
            "3",
            "-ta",
            "3",
            "-td",
            "3",
            "127.0.0.1",
            str(args.port),
            str(args.source),
        ]
    start = time.monotonic()
    reason = "exited"
    child = None
    logfile = args.directory / (args.mode + ".log")
    with logfile.open("ab") as output:
        try:
            child = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
            )
            (args.directory / (args.mode + "-process.json")).write_text(
                json.dumps(
                    {"pid": child.pid, "guardian_pid": os.getpid(), "port": args.port}
                ),
                encoding="utf-8",
            )
            while child.poll() is None:
                if lost.wait(0.03):
                    reason = "parent-eof"
                    break
                if time.monotonic() - start > (12 if args.mode == "sender" else 180):
                    reason = "deadline"
                    break
                if logfile.stat().st_size > 1_000_000:
                    reason = "log-budget"
                    break
        finally:
            if child is not None and child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=2)
    print(
        json.dumps(
            {
                "returncode": child.returncode,
                "reason": reason,
                "native_pid": child.pid,
                "elapsed_ms": round((time.monotonic() - start) * 1000, 3),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
