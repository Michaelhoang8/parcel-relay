"""Recheck retained native evidence using the independent stdlib oracle."""

import argparse
import hashlib
import json
import tempfile
import zipfile
from pathlib import Path

from verify_transfer import verify_export


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def verify(folder):
    qualification = json.loads((folder / "qualification.json").read_bytes())
    cases = qualification["cases"] + [qualification["process_kill"]["final"]]
    if {case["name"] for case in cases} != {
        "clean",
        "lost-response",
        "receiver-offline",
        "conflicting-pixels",
        "conflict-resolved",
        "cancelled",
        "process-kill-recovery",
    }:
        raise ValueError("Qualification case inventory differs")
    results = []
    for case in cases:
        for filename, digest in case["files"].items():
            if (
                Path(filename).name != filename
                or sha((folder / filename).read_bytes()) != digest
            ):
                raise ValueError("Retained evidence hash mismatch")
        exported = json.loads((folder / (case["name"] + ".json")).read_bytes())
        if exported["run"]["method"] != qualification["method"]:
            raise ValueError("Case differs from qualification method")
        with tempfile.TemporaryDirectory() as temporary:
            received = Path(temporary)
            with zipfile.ZipFile(folder / (case["name"] + "-received.zip")) as archive:
                expected = {row["file"] for row in exported["receipts"]}
                if (
                    len(archive.namelist()) != len(expected)
                    or set(archive.namelist()) != expected
                ):
                    raise ValueError(
                        "Received archive membership differs from receipts"
                    )
                for entry in archive.infolist():
                    if (
                        Path(entry.filename).name != entry.filename
                        or entry.file_size > 2_000_000
                    ):
                        raise ValueError("Unsafe or oversized receipt member")
                    (received / entry.filename).write_bytes(archive.read(entry))
            checked = verify_export(exported, received)
        if (
            checked["accepted_unique_uids"] != case["accepted"]
            or checked["acknowledged_unique_uids"] != case["acknowledged"]
            or checked["attempts"] != case["attempts"]
            or checked["physical_received_files_checked"] != case["physical_receipts"]
        ):
            raise ValueError("Qualification summary differs from independent replay")
        results.append({"name": case["name"], **checked})
    return {
        "passed": True,
        "verifier_sources": {
            path.name: sha(path.read_bytes())
            for path in (Path(__file__), Path(__file__).with_name("verify_transfer.py"))
        },
        "method_id": qualification["method"]["id"],
        "qualification_sha256": sha((folder / "qualification.json").read_bytes()),
        "cases": results,
        "scope": "Independent raw DICOM/source checks and event-derived projection replay against exact retained native exports and physical-file ZIPs. Native processes are not re-executed by this verifier.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = verify(args.folder)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {
                "passed": True,
                "cases": len(report["cases"]),
                "physical_files": sum(
                    case["physical_received_files_checked"] for case in report["cases"]
                ),
            }
        )
    )


if __name__ == "__main__":
    main()
