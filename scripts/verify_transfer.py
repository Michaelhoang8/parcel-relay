"""Independent bounded DICOM/source/event oracle; no relay or pydicom imports.

This is a verifier for one pinned uncompressed physical-phantom MR profile,
not a general DICOM toolkit or a clinical validator. PS3.5 sequence delimiters
are parsed structurally, including undefined-length SQ and Item values.
"""

import argparse
from array import array
from collections import Counter
import csv
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import re
import sqlite3
import struct
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SYNTAX = "1.2.840.10008.1.2.1"
MR_CLASS = "1.2.840.10008.5.1.4.1.1.4"
LONG_VR = {
    b"OB",
    b"OD",
    b"OF",
    b"OL",
    b"OV",
    b"OW",
    b"SQ",
    b"SV",
    b"UC",
    b"UN",
    b"UR",
    b"UT",
    b"UV",
}
VRS = LONG_VR | {
    b"AE",
    b"AS",
    b"AT",
    b"CS",
    b"DA",
    b"DS",
    b"DT",
    b"FD",
    b"FL",
    b"IS",
    b"LO",
    b"LT",
    b"PN",
    b"SH",
    b"SL",
    b"SS",
    b"ST",
    b"TM",
    b"UI",
    b"UL",
    b"US",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode()


def decode(raw):
    def pairs(values):
        result = {}
        for key, value in values:
            require(key not in result, "Duplicate JSON key")
            result[key] = value
        return result

    def invalid(_):
        raise ValueError("Non-finite JSON")

    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)


@dataclass
class Parsed:
    fields: dict
    pixels: bytes
    pixel_offset: int


class Reader:
    def __init__(self, raw):
        require(
            isinstance(raw, bytes) and 132 <= len(raw) <= 2_000_000, "DICOM byte bound"
        )
        require(raw[128:132] == b"DICM", "Missing Part 10 prefix")
        self.raw = raw
        self.position = 132
        self.count = 0
        self.elements = {}

    def take(self, count, end):
        require(0 <= count <= end - self.position, "Truncated DICOM value")
        start = self.position
        self.position += count
        return self.raw[start : self.position]

    def marker(self, end):
        tag = struct.unpack("<HH", self.take(4, end))
        size = struct.unpack("<I", self.take(4, end))[0]
        return tag, size

    def sequence(self, end, undefined, depth):
        require(depth <= 16, "Sequence nesting bound")
        while self.position < end:
            tag, size = self.marker(end)
            if tag == (0xFFFE, 0xE0DD):
                require(undefined and size == 0, "Unexpected sequence delimiter")
                return
            require(tag == (0xFFFE, 0xE000), "Expected sequence item")
            if size == 0xFFFFFFFF:
                self.dataset(end, (0xFFFE, 0xE00D), depth + 1)
            else:
                require(
                    size % 2 == 0 and size <= end - self.position, "Invalid item length"
                )
                target = self.position + size
                self.dataset(target, None, depth + 1)
                require(self.position == target, "Item boundary mismatch")
        require(not undefined, "Missing sequence delimiter")

    def dataset(self, end, closing, depth=0):
        require(depth <= 16, "Dataset nesting bound")
        previous = None
        while self.position < end:
            start = self.position
            tag = struct.unpack("<HH", self.take(4, end))
            if tag[0] == 0xFFFE:
                size = struct.unpack("<I", self.take(4, end))[0]
                require(tag == closing and size == 0, "Unexpected item delimiter")
                return
            require(
                tag[0] != 0xFFFF and (previous is None or tag > previous),
                "Duplicate or unordered DICOM tag",
            )
            if depth:
                require(
                    tag[0] not in (0, 2, 6),
                    "Forbidden metadata group inside sequence item",
                )
            previous = tag
            self.count += 1
            require(self.count <= 20000, "Element count bound")
            vr = self.take(2, end)
            require(vr in VRS, "Unsupported explicit VR")
            if vr in LONG_VR:
                require(self.take(2, end) == b"\0\0", "Nonzero reserved VR bytes")
                size = struct.unpack("<I", self.take(4, end))[0]
            else:
                size = struct.unpack("<H", self.take(2, end))[0]
            offset = self.position
            if size == 0xFFFFFFFF:
                require(
                    vr == b"SQ",
                    "Only SQ undefined lengths are supported by this uncompressed profile",
                )
                self.sequence(end, True, depth + 1)
            elif vr == b"SQ":
                require(
                    size % 2 == 0 and size <= end - self.position,
                    "Sequence length bound",
                )
                target = self.position + size
                self.sequence(target, False, depth + 1)
                require(self.position == target, "Sequence boundary mismatch")
            else:
                require(size % 2 == 0, "Odd DICOM value length")
                self.take(size, end)
            if depth == 0:
                self.elements[tag] = (
                    vr,
                    self.raw[offset : self.position],
                    offset,
                    start,
                )
        require(closing is None, "Missing item delimiter")


def parse_dicom(raw):
    reader = Reader(raw)
    reader.dataset(len(raw), None)
    elements = reader.elements

    def value(tag, vr):
        require(
            tag in elements and elements[tag][0] in vr, f"Missing or wrong VR for {tag}"
        )
        return elements[tag][1]

    def text(tag, vr=(b"UI",)):
        return value(tag, vr).decode("ascii").rstrip(" \0")

    def number(tag):
        data = value(tag, (b"US",))
        require(len(data) == 2, "Invalid US length")
        return struct.unpack("<H", data)[0]

    def decimals(tag, count):
        values = text(tag, (b"DS",)).split("\\")
        require(
            len(values) == count and all(Decimal(v).is_finite() for v in values),
            "Invalid decimal geometry",
        )
        return values

    syntax = text((2, 0x10))
    require(syntax == SYNTAX, "Only Explicit VR Little Endian is supported")
    identifiers = {
        "sop_instance_uid": text((8, 0x18)),
        "sop_class_uid": text((8, 0x16)),
        "study_instance_uid": text((0x20, 0x0D)),
        "series_instance_uid": text((0x20, 0x0E)),
    }
    require(
        all(
            re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", value) and len(value) <= 64
            for value in identifiers.values()
        ),
        "Invalid UID",
    )
    require(identifiers["sop_class_uid"] == MR_CLASS, "Unsupported SOP class")
    require(
        text((2, 2)) == identifiers["sop_class_uid"]
        and text((2, 3)) == identifiers["sop_instance_uid"],
        "File meta and dataset UIDs differ",
    )
    rows, columns = number((0x28, 0x10)), number((0x28, 0x11))
    fields = {
        **identifiers,
        "instance_number": int(text((0x20, 0x13), (b"IS",))),
        "rows": rows,
        "columns": columns,
        "bits_allocated": number((0x28, 0x100)),
        "bits_stored": number((0x28, 0x101)),
        "high_bit": number((0x28, 0x102)),
        "pixel_representation": number((0x28, 0x103)),
        "photometric_interpretation": text((0x28, 4), (b"CS",)),
        "samples_per_pixel": number((0x28, 2)),
        "position_mm": decimals((0x20, 0x32), 3),
        "orientation": decimals((0x20, 0x37), 6),
        "pixel_spacing_mm": decimals((0x28, 0x30), 2),
        "transfer_syntax_uid": syntax,
        "window_center": text((0x28, 0x1050), (b"DS",)),
        "window_width": text((0x28, 0x1051), (b"DS",)),
    }
    require(
        (
            rows,
            columns,
            fields["bits_allocated"],
            fields["bits_stored"],
            fields["high_bit"],
            fields["pixel_representation"],
            fields["samples_per_pixel"],
        )
        == (512, 416, 16, 12, 11, 0, 1),
        "Outside the pinned pixel profile",
    )
    require(
        fields["photometric_interpretation"] == "MONOCHROME2",
        "Unsupported photometric profile",
    )
    if (0x28, 8) in elements:
        require(int(text((0x28, 8), (b"IS",))) == 1, "Multiframe data is not supported")
    pixels = value((0x7FE0, 0x10), (b"OW",))
    require(
        len(pixels) == rows * columns * 2,
        "Pixel byte count differs from declared dimensions",
    )
    words = array("H", pixels)
    if sys.byteorder != "little":
        words.byteswap()
    require(
        max(words) < 4096, "Stored sample exceeds the declared 12-bit unsigned range"
    )
    fields.update(
        {"sha256": sha(raw), "bytes": len(raw), "pixel_data_sha256": sha(pixels)}
    )
    return Parsed(fields, pixels, elements[(0x7FE0, 0x10)][2])


def same_field(actual, expected, name):
    if name in {"position_mm", "orientation", "pixel_spacing_mm"}:
        return [Decimal(v) for v in actual] == [Decimal(v) for v in expected]
    if name in {"window_center", "window_width"}:
        return Decimal(actual) == Decimal(expected)
    return actual == expected


def source_records(folder=None):
    folder = folder or ROOT / "sources"
    manifest_raw = (folder / "manifest.json").read_bytes()
    manifest = decode(manifest_raw)
    archive_raw = (folder / "rider-phantom-series.zip").read_bytes()
    require(
        sha(archive_raw) == manifest["archive"]["sha256"]
        and len(archive_raw) == manifest["archive"]["bytes"],
        "Source archive identity mismatch",
    )
    require(
        manifest["licence"] == "Creative Commons Attribution 3.0 Unported",
        "Source licence qualifier changed",
    )
    require(
        manifest["licence_url"] == "https://creativecommons.org/licenses/by/3.0/",
        "Source licence URL changed",
    )
    for name, expected in manifest["metadata_files"].items():
        require(
            name in {"selected-series.json", "publisher-sops.json"},
            "Unexpected source metadata path",
        )
        require(
            sha((folder / name).read_bytes()) == expected,
            "Source metadata hash mismatch",
        )
    api = decode((folder / "selected-series.json").read_bytes())
    sops = {
        v["SOPInstanceUID"]
        for v in decode((folder / "publisher-sops.json").read_bytes())
    }
    entries = {v["file"]: v for v in manifest["instances"]}
    require(
        len(entries) == len(manifest["instances"]) == 12,
        "Incomplete or duplicate source inventory",
    )
    parsed = {}
    with zipfile.ZipFile(io.BytesIO(archive_raw)) as archive:
        names = archive.namelist()
        require(
            len(names) == len(set(names)) == 13
            and set(names) == {*entries, "md5hashes.csv"},
            "Unexpected ZIP inventory",
        )
        hashes = list(
            csv.DictReader(io.StringIO(archive.read("md5hashes.csv").decode()))
        )
        require(
            len(hashes) == 12 and {v["Filename"] for v in hashes} == set(entries),
            "Incomplete publisher MD5 inventory",
        )
        md5s = {v["Filename"]: v["MD5Hash"] for v in hashes}
        for name, entry in entries.items():
            info = archive.getinfo(name)
            require(info.file_size <= 2_000_000, "Source ZIP member bound")
            raw = archive.read(name)
            require(
                hashlib.md5(raw).hexdigest() == md5s[name] == entry["publisher_md5"],
                "Publisher MD5 mismatch",
            )
            item = parse_dicom(raw)
            for key, expected in entry.items():
                if key in item.fields:
                    require(
                        same_field(item.fields[key], expected, key),
                        f"Source DICOM field mismatch: {name}/{key}",
                    )
            uid = item.fields["sop_instance_uid"]
            require(uid not in parsed, "Duplicate source SOP UID")
            item.fields["file"] = name
            parsed[uid] = item
    require(
        set(parsed) == sops and len(parsed) == api["ImageCount"] == 12,
        "Publisher SOP set/count mismatch",
    )
    require(
        sum(v.fields["bytes"] for v in parsed.values()) == api["FileSize"] == 5952656,
        "Publisher uncompressed byte total mismatch",
    )
    ordered = sorted(parsed.values(), key=lambda v: Decimal(v.fields["position_mm"][2]))
    require(
        [v.fields["instance_number"] for v in ordered] == list(range(1, 13)),
        "Instance order differs from spatial order",
    )
    require(
        [Decimal(v.fields["position_mm"][2]) for v in ordered]
        == [Decimal("-27.5") + 5 * i for i in range(12)],
        "Unexpected slice positions",
    )
    source_id = sha(
        canonical({"manifest": sha(manifest_raw), "archive": sha(archive_raw)})
    )
    return manifest, parsed, source_id


MATCH_FIELDS = (
    "sop_class_uid",
    "sop_instance_uid",
    "study_instance_uid",
    "series_instance_uid",
    "rows",
    "columns",
    "instance_number",
    "pixel_data_sha256",
)


def verify_export(export, received=None, database=None):
    source, objects, source_id = source_records()
    require(
        export.get("schema") == 1
        and export["source"] == source
        and export["run"]["source_id"] == source_id,
        "Export/source identity differs",
    )
    run = export["run"]["id"]
    method = dict(export["run"]["method"])
    method_id = method.pop("id")
    require(sha(canonical(method)) == method_id, "Historical method digest mismatch")
    require(
        len(export["source_items"]) == 12
        and {v["sop_instance_uid"] for v in export["source_items"]} == set(objects),
        "Source projection count/UID set",
    )
    for item in export["source_items"]:
        expected = objects[item["sop_instance_uid"]].fields
        for key in (
            *MATCH_FIELDS,
            "bytes",
            "sha256",
            "file",
            "position_mm",
            "window_center",
            "window_width",
        ):
            require(
                same_field(item[key], expected[key], key),
                f"Source projection differs: {key}",
            )
    deliveries = {v["uid"]: v for v in export["deliveries"]}
    require(
        len(deliveries) == len(export["deliveries"]) == 12
        and set(deliveries) == set(objects),
        "Delivery projection must contain the complete selected source",
    )
    attempts = {v["id"]: v for v in export["attempts"]}
    require(
        len(attempts) == len(export["attempts"]) <= 60,
        "Attempt inventory bound or duplicates",
    )
    receipts = {v["file"]: v for v in export["receipts"]}
    require(
        len(receipts) == len(export["receipts"]) <= 60,
        "Receipt inventory bound or duplicates",
    )
    physical = 0
    known_conflicts = 0
    for name, receipt in receipts.items():
        require(
            Path(name).name == name and re.fullmatch(r"[A-Za-z0-9._-]{1,180}", name),
            "Unsafe receipt filename",
        )
        detail = receipt["detail"]
        require(
            receipt["uid"] == detail.get("sop_instance_uid"),
            "Receipt UID differs from parsed-detail UID",
        )
        require(
            receipt["run_id"] == run
            and detail["classification"] == receipt["classification"]
            and receipt["classification"] in {"accepted", "duplicate", "quarantined"},
            "Receipt classification identity",
        )
        actual = None
        if received is not None:
            raw = (received / name).read_bytes()
            require(
                sha(raw) == detail["sha256"] and len(raw) == detail["bytes"],
                "Received physical bytes differ",
            )
            actual = parse_dicom(raw)
            for key in MATCH_FIELDS:
                require(
                    actual.fields[key] == detail[key], f"Received field differs: {key}"
                )
            physical += 1
        expected = objects.get(receipt["uid"])
        agrees = expected is not None and all(
            detail.get(key) == expected.fields[key] for key in MATCH_FIELDS
        )
        if receipt["classification"] in {"accepted", "duplicate"}:
            require(
                agrees, "Accepted/duplicate UID or pixels differ from original source"
            )
        else:
            require(
                not agrees,
                "Quarantine reason is outside this oracle's UID/pixel scope; cannot independently establish it",
            )
            if (
                actual
                and expected
                and actual.fields["pixel_data_sha256"]
                != expected.fields["pixel_data_sha256"]
            ):
                mutated = bytes([expected.pixels[0] ^ 1]) + expected.pixels[1:]
                require(
                    actual.pixels == mutated,
                    "Conflict differs from the declared one-bit authored fixture",
                )
                known_conflicts += 1
    events = export["events"]
    require(
        len(events) <= 10000 and all(v["run_id"] == run for v in events),
        "Event scope/bound",
    )
    require(
        all(a["sequence"] < b["sequence"] for a, b in zip(events, events[1:])),
        "Event sequence is not strictly ordered",
    )
    accepted, acknowledged, seen_receipts, started, ended = (
        {},
        set(),
        set(),
        set(),
        set(),
    )
    for event in events:
        detail = event["detail"]
        if event["kind"] == "association-started":
            identifier = detail["attempt"]
            require(
                identifier in attempts and identifier not in started,
                "Unknown/duplicate attempt start",
            )
            require(
                attempts[identifier]["uid"] == detail["uid"]
                and attempts[identifier]["fault"] == detail["fault"],
                "Attempt-start identity mismatch",
            )
            started.add(identifier)
        elif event["kind"] == "object-reconciled":
            name = detail["file"]
            require(
                name in receipts and name not in seen_receipts,
                "Unknown/duplicate receipt event",
            )
            row = receipts[name]
            require(
                row["uid"] == detail["uid"]
                and row["classification"] == detail["classification"],
                "Reconciliation event differs",
            )
            if row["classification"] == "accepted":
                require(
                    row["uid"] not in accepted,
                    "Two first-accepted files for one SOP UID",
                )
                accepted[row["uid"]] = name
            if row["classification"] == "duplicate":
                require(
                    row["uid"] in accepted, "Duplicate precedes a verified original"
                )
            seen_receipts.add(name)
        elif event["kind"] == "association-ended":
            identifier = detail["attempt"]
            require(
                identifier in started and identifier not in ended,
                "Attempt ended without one start",
            )
            item = attempts[identifier]
            result = item["result"]
            require(
                type(result["returncode"]) is int
                and type(result["response_forwarded"]) is bool
                and type(result["response_observed"]) is bool
                and (result["status"] is None or type(result["status"]) is int),
                "Invalid native result field types",
            )
            require(
                not result["response_forwarded"] or result["response_observed"],
                "Forwarded response was not observed",
            )
            native_ack = (
                result["returncode"] == 0
                and result["response_forwarded"] is True
                and result["status"] == 0
            )
            state = (
                "acknowledged"
                if native_ack and item["uid"] in accepted
                else "quarantined"
                if native_ack
                else "unknown"
                if result["response_observed"]
                else "failed"
            )
            require(
                item["state"] == detail["state"] == state
                and detail["native_acknowledged"] is native_ack,
                "Native ACK/application acceptance projection mismatch",
            )
            if state == "acknowledged":
                acknowledged.add(item["uid"])
            ended.add(identifier)
    require(
        started == set(attempts) and seen_receipts == set(receipts),
        "Incomplete event projection",
    )
    for key, item in attempts.items():
        require(
            item["run_id"] == run and item["uid"] in objects, "Attempt run/UID differs"
        )
        if key not in ended:
            require(
                item["state"] == "unknown" and item["result"] is None,
                "Unended attempt must remain explicitly unknown",
            )
    for uid, delivery in deliveries.items():
        require(
            delivery["run_id"] == run
            and delivery["ordinal"] == objects[uid].fields["instance_number"],
            "Delivery ordinal differs",
        )
        require(
            delivery["accepted_file"] == accepted.get(uid)
            and delivery["acknowledged"] == int(uid in acknowledged),
            "Delivery row differs from event-derived durable receipt/ACK",
        )
        ordinals = sorted(v["ordinal"] for v in attempts.values() if v["uid"] == uid)
        require(
            ordinals == list(range(1, len(ordinals) + 1)) and len(ordinals) <= 5,
            "Attempt retry ordinals differ",
        )
    reconciliation = [
        {
            "ordinal": v["ordinal"],
            "uid": uid,
            "acknowledged": int(uid in acknowledged),
            "accepted_file": accepted.get(uid),
            "attempts": sum(a["uid"] == uid for a in attempts.values()),
            "duplicates": sum(
                r["uid"] == uid and r["classification"] == "duplicate"
                for r in receipts.values()
            ),
            "quarantined": sum(
                r["uid"] == uid and r["classification"] == "quarantined"
                for r in receipts.values()
            ),
        }
        for uid, v in sorted(deliveries.items(), key=lambda pair: pair[1]["ordinal"])
    ]
    require(
        reconciliation == export["reconciliation"],
        "SQL reconciliation projection differs from independent event counts",
    )
    if export["run"]["state"] == "completed":
        require(
            len(accepted) == len(acknowledged) == 12,
            "Completed run is missing accepted/acknowledged UIDs",
        )
    if database is not None:
        connection = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        try:
            rows = [
                dict(v)
                for v in connection.execute(
                    "SELECT * FROM deliveries WHERE run_id=? ORDER BY ordinal", (run,)
                )
            ]
            require(
                rows == export["deliveries"],
                "Live read-only SQL delivery rows differ from export",
            )
        finally:
            connection.close()
    return {
        "passed": True,
        "run_id": run,
        "source_id": source_id,
        "source_instances": 12,
        "source_bytes": 5952656,
        "source_pixels": 12 * 512 * 416,
        "physical_received_files_checked": physical,
        "authored_one_bit_conflicts_checked": known_conflicts,
        "accepted_unique_uids": len(accepted),
        "acknowledged_unique_uids": len(acknowledged),
        "receipt_classes": dict(
            Counter(v["classification"] for v in receipts.values())
        ),
        "attempts": len(attempts),
        "events": len(events),
        "independent_reconciliation": reconciliation,
        "sql_rows_checked": database is not None,
        "scope": "Stdlib Part 10/Explicit-VR-LE parser, complete publisher source, UID/pixel checks and independent event-to-delivery/reconciliation replay. Physical received-file verification is only claimed when --received is supplied.",
        "limits": "Not a general DICOM or clinical validator. pydicom semantic_sha256 is explicitly not recomputed; arbitrary metadata-only quarantine is outside this closed UID/pixel fixture scope. No native transfer or GUI execution by this oracle.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", dest="export_path", type=Path)
    parser.add_argument("--received", type=Path)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.export_path:
        accepted_bytes = args.export_path.read_bytes()
        result = verify_export(decode(accepted_bytes), args.received, args.database)
        result["export_sha256"] = sha(accepted_bytes)
    else:
        _, objects, identifier = source_records()
        result = {
            "passed": True,
            "scope": "Source-only independent bounded DICOM parser",
            "source_id": identifier,
            "instances": len(objects),
            "bytes": sum(v.fields["bytes"] for v in objects.values()),
        }
    result["verifier_sha256"] = sha(Path(__file__).read_bytes().replace(b"\r\n", b"\n"))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        json.dumps(
            {
                key: value
                for key, value in result.items()
                if key != "independent_reconciliation"
            }
        )
    )


if __name__ == "__main__":
    main()
