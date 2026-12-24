"""Offline replay of actual browser downloads and exact retained receiver ZIPs."""

import argparse
import csv
import hashlib
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import zipfile

from verify_transfer import source_records, verify_export

ROOT = Path(__file__).resolve().parents[1]
STEMS = ("browser-conflict", "browser-recovered")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def verify(folder):
    cases, bindings, exports = [], {}, []
    qualification = json.loads(
        (folder / "qualification/qualification.json").read_bytes()
    )
    for stem in STEMS:
        path = folder / f"{stem}.json"
        raw = path.read_bytes()
        exported = json.loads(raw)
        bindings[path.name] = sha(raw)
        if exported["run"]["method"] != qualification["method"]:
            raise ValueError("Browser export differs from the qualified method")
        archive_path = folder / f"{stem}-received.zip"
        archive_raw = archive_path.read_bytes()
        bindings[archive_path.name] = sha(archive_raw)
        with tempfile.TemporaryDirectory() as temporary:
            received = Path(temporary)
            with zipfile.ZipFile(BytesIO(archive_raw)) as archive:
                expected = {row["file"] for row in exported["receipts"]}
                if (
                    len(archive.namelist()) != len(expected)
                    or set(archive.namelist()) != expected
                ):
                    raise ValueError(
                        "Browser receiver ZIP inventory differs from receipts"
                    )
                for entry in archive.infolist():
                    if (
                        Path(entry.filename).name != entry.filename
                        or "/" in entry.filename
                        or "\\" in entry.filename
                        or entry.file_size > 2_000_000
                    ):
                        raise ValueError("Unsafe or oversized browser receiver member")
                    (received / entry.filename).write_bytes(archive.read(entry))
            report = verify_export(exported, received)
        cases.append({"snapshot": stem, **report})
        exports.append(exported)
    before, after = exports
    if (
        before["run"]["id"] != after["run"]["id"]
        or before["run"]["specification"] != after["run"]["specification"]
        or before["run"]["specification"]["scenario"] != "conflicting-pixels"
        or before["run"]["specification"]["target"] != 6
        or before["run"]["state"] != "needs_review"
        or after["run"]["state"] != "completed"
        or (cases[0]["accepted_unique_uids"], cases[1]["accepted_unique_uids"])
        != (11, 12)
        or (len(before["receipts"]), len(after["receipts"])) != (12, 13)
        or after["events"][: len(before["events"])] != before["events"]
        or after["receipts"][: len(before["receipts"])] != before["receipts"]
    ):
        raise ValueError("Browser conflict/recovery chronology differs")
    if [row["revision"] for row in after["reviews"]] != [1, 2] or after["run"][
        "classification"
    ] != "resolved":
        raise ValueError("Browser review revisions or final classification differ")
    csv_path = folder / "browser-reconciliation.csv"
    csv_raw = csv_path.read_bytes()
    bindings[csv_path.name] = sha(csv_raw)
    rows = list(csv.DictReader(StringIO(csv_raw.decode("utf-8"), newline="")))
    expected = [
        {key: "" if value is None else str(value) for key, value in row.items()}
        for row in after["reconciliation"]
    ]
    if rows != expected:
        raise ValueError(
            "Downloaded browser CSV differs from independently replayed rows"
        )
    _, objects, _ = source_records()
    uid = after["source_items"][5]["sop_instance_uid"]
    pixel = objects[uid].pixels[(256 * 416 + 208) * 2 : (256 * 416 + 208) * 2 + 2]
    if pixel != bytes.fromhex("5702"):
        raise ValueError("Displayed source pixel differs")
    return {
        "passed": True,
        "method_id": qualification["method"]["id"],
        "files": bindings,
        "verifier_sources": {
            path.name: sha(path.read_bytes())
            for path in (Path(__file__), Path(__file__).with_name("verify_transfer.py"))
        },
        "cases": cases,
        "csv_rows_exact": len(rows),
        "review_revisions": [1, 2],
        "pixel_check": {
            "slice": 6,
            "row": 256,
            "column": 208,
            "stored_value": 599,
            "little_endian": "57 02",
        },
        "scope": "Replays exact retained browser JSON/CSV downloads and receiver ZIPs using the independent stdlib parser. Checks 12 historical and 13 final physical files; they are two snapshots of one run. No live SQLite, native process or browser access by this offline verifier. The separately retained browser-independent.json records the original read-only live SQLite comparison.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT / "evidence")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.folder)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {
                "passed": True,
                "physical_receipt_checks": sum(
                    case["physical_received_files_checked"] for case in result["cases"]
                ),
                "csv_rows": result["csv_rows_exact"],
            }
        )
    )


if __name__ == "__main__":
    main()
