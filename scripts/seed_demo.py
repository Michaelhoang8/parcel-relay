import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from relay.service import Service


def wait(service, ident, seconds=90):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        snapshot = service.store.snapshot(ident)
        if snapshot["run"]["state"] not in ("queued", "running"):
            return snapshot
        time.sleep(0.05)
    raise RuntimeError("Native transfer did not finish within the bounded wait")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, default=ROOT / ".runtime" / "demo")
    args = parser.parse_args()
    service = Service(args.workspace)
    try:
        for scenario, title in (
            ("clean", "Everything works"),
            ("receiver-offline", "The other end was off"),
            ("conflicting-pixels", "A changed picture, same ID"),
            ("lost-response", "A lost “got it”"),
        ):
            ident, _ = service.create(
                "demo-" + scenario, {"title": title, "scenario": scenario, "target": 4}
            )
            snapshot = wait(service, ident)
            expected = (
                "needs_review" if scenario == "conflicting-pixels" else "completed"
            )
            if snapshot["run"]["state"] != expected:
                raise RuntimeError(json.dumps(snapshot["events"][-1]))
            print(
                json.dumps(
                    {
                        "id": ident,
                        "scenario": scenario,
                        "state": snapshot["run"]["state"],
                    }
                ),
                flush=True,
            )
    finally:
        service.close()


if __name__ == "__main__":
    main()
