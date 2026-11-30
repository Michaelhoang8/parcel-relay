"""Independent verifier regressions. Authored mutations are not publisher data."""

import copy
from contextlib import closing
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest
import zipfile

from scripts import verify_transfer as oracle


def element(group, tag, vr, data, undefined=False):
    header = struct.pack("<HH", group, tag) + vr
    if vr in oracle.LONG_VR:
        return (
            header
            + b"\0\0"
            + struct.pack("<I", 0xFFFFFFFF if undefined else len(data))
            + data
        )
    return header + struct.pack("<H", len(data)) + data


def marker(kind, size=0):
    return struct.pack("<HHI", 0xFFFE, kind, size)


class OracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest, cls.objects, cls.source_id = oracle.source_records()
        cls.ordered = sorted(
            cls.objects.values(), key=lambda v: v.fields["instance_number"]
        )
        with zipfile.ZipFile(
            oracle.ROOT / "sources/rider-phantom-series.zip"
        ) as archive:
            cls.raw = archive.read(cls.ordered[0].fields["file"])

    def fixture(self):
        """One source object accepted, eleven pending; no transfer is claimed."""
        run = "1" * 32
        source = self.ordered[0].fields
        uid = source["sop_instance_uid"]
        method = {
            "protocol": "Authored oracle test fixture",
            "sources": {},
            "native": {},
        }
        method["id"] = oracle.sha(oracle.canonical(method))
        deliveries = [
            {
                "run_id": run,
                "uid": v.fields["sop_instance_uid"],
                "ordinal": v.fields["instance_number"],
                "acknowledged": int(v is self.ordered[0]),
                "accepted_file": "original.dcm" if v is self.ordered[0] else None,
            }
            for v in self.ordered
        ]
        attempts = [
            {
                "id": "a" * 32,
                "run_id": run,
                "uid": uid,
                "ordinal": 1,
                "state": "acknowledged",
                "fault": "none",
                "result": {
                    "returncode": 0,
                    "response_forwarded": True,
                    "response_observed": True,
                    "status": 0,
                },
            }
        ]
        receipts = [
            {
                "run_id": run,
                "file": "original.dcm",
                "uid": uid,
                "classification": "accepted",
                "detail": {
                    **source,
                    "classification": "accepted",
                    "semantic_sha256": "not verified by this oracle",
                },
            }
        ]
        events = [
            {
                "sequence": 17,
                "run_id": run,
                "kind": "association-started",
                "detail": {"attempt": "a" * 32, "uid": uid, "fault": "none"},
            },
            {
                "sequence": 18,
                "run_id": run,
                "kind": "object-reconciled",
                "detail": {
                    "file": "original.dcm",
                    "uid": uid,
                    "classification": "accepted",
                },
            },
            {
                "sequence": 19,
                "run_id": run,
                "kind": "association-ended",
                "detail": {
                    "attempt": "a" * 32,
                    "state": "acknowledged",
                    "native_acknowledged": True,
                },
            },
        ]
        reconciliation = [
            {
                "ordinal": v["ordinal"],
                "uid": v["uid"],
                "acknowledged": v["acknowledged"],
                "accepted_file": v["accepted_file"],
                "attempts": int(v["ordinal"] == 1),
                "duplicates": 0,
                "quarantined": 0,
            }
            for v in deliveries
        ]
        return {
            "schema": 1,
            "run": {
                "id": run,
                "state": "needs_review",
                "source_id": self.source_id,
                "method": method,
            },
            "source": self.manifest,
            "source_items": [v.fields for v in self.ordered],
            "deliveries": deliveries,
            "attempts": attempts,
            "receipts": receipts,
            "events": events,
            "reviews": [],
            "reconciliation": reconciliation,
        }

    def change_element(self, tag, replacement):
        reader = oracle.Reader(self.raw)
        reader.dataset(len(self.raw), None)
        _, value, offset, start = reader.elements[tag]
        return self.raw[:start] + replacement + self.raw[offset + len(value) :]

    def test_full_source_and_physical_receipt(self):
        self.assertEqual(len(self.objects), 12)
        self.assertEqual(sum(v.fields["bytes"] for v in self.objects.values()), 5952656)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "original.dcm").write_bytes(self.raw)
            report = oracle.verify_export(self.fixture(), root)
            self.assertEqual(report["physical_received_files_checked"], 1)
            self.assertEqual(report["accepted_unique_uids"], 1)
            self.assertEqual(report["source_pixels"], 2555904)

    def test_defined_and_undefined_nested_sequences(self):
        # A trailing private SQ is structurally parsed, never used for source identity.
        leaf = element(0x0010, 0x0010, b"PN", b"FIXTURE ")
        nested = element(0x0011, 0x0010, b"SQ", marker(0xE000, len(leaf)) + leaf)
        for undefined_item in (False, True):
            for undefined_sequence in (False, True):
                item = (
                    marker(0xE000, 0xFFFFFFFF if undefined_item else len(nested))
                    + nested
                )
                if undefined_item:
                    item += marker(0xE00D)
                if undefined_sequence:
                    item += marker(0xE0DD)
                raw = self.raw + element(
                    0x8001, 0x0010, b"SQ", item, undefined_sequence
                )
                with self.subTest(item=undefined_item, sequence=undefined_sequence):
                    self.assertEqual(
                        oracle.parse_dicom(raw).pixels, self.ordered[0].pixels
                    )

    def test_sequence_truncation_and_wrong_delimiters_rejected(self):
        bad = [
            marker(0xE000, 0xFFFFFFFF),
            marker(0xE000, 0xFFFFFFFF) + marker(0xE0DD),
            marker(0xE000, 0xFFFFFFFF) + marker(0xE00D, 2) + marker(0xE0DD),
            marker(0xE000, 3) + b"abc" + marker(0xE0DD),
            marker(0xE0DD, 4),
        ]
        for payload in bad:
            with self.subTest(payload=payload.hex()):
                with self.assertRaises(ValueError):
                    oracle.parse_dicom(
                        self.raw + element(0x8001, 0x10, b"SQ", payload, True)
                    )

    def test_invalid_vr_length_tag_and_pixel_contracts(self):
        cases = [
            self.raw[:-1],
            self.raw + element(0x7FE0, 0x10, b"OW", b"\0\0"),
            self.raw + element(0x8001, 0x10, b"ZZ", b"aa"),
            self.raw + element(0x8001, 0x10, b"LO", b"a"),
            self.change_element(
                (0x28, 0x10), element(0x28, 0x10, b"US", struct.pack("<H", 511))
            ),
            self.change_element(
                (0x28, 0x100), element(0x28, 0x100, b"US", struct.pack("<H", 8))
            ),
            self.change_element((0x28, 0x10), element(0x28, 0x10, b"IS", b"512 ")),
            self.change_element(
                (2, 0x10), element(2, 0x10, b"UI", b"1.2.840.10008.1.2.2\0")
            ),
        ]
        parsed = oracle.parse_dicom(self.raw)
        high_bit = bytearray(self.raw)
        high_bit[parsed.pixel_offset : parsed.pixel_offset + 2] = struct.pack(
            "<H", 4096
        )
        cases.append(bytes(high_bit))
        for index, raw in enumerate(cases):
            with self.subTest(index=index):
                with self.assertRaises(ValueError):
                    oracle.parse_dicom(raw)

    def test_sequence_depth_and_file_bounds(self):
        payload = element(0x0010, 0x10, b"PN", b"AB")
        for _ in range(20):
            payload = element(
                0x0011, 0x10, b"SQ", marker(0xE000, len(payload)) + payload
            )
        with self.assertRaises(ValueError):
            oracle.parse_dicom(
                self.raw
                + element(0x8001, 0x10, b"SQ", marker(0xE000, len(payload)) + payload)
            )
        for raw in (b"", b"\0" * 2_000_001, b"\0" * 132):
            with self.assertRaises(ValueError):
                oracle.parse_dicom(raw)

    def test_lost_reply_is_not_acknowledged(self):
        value = self.fixture()
        value["attempts"][0]["state"] = "unknown"
        value["attempts"][0]["result"].update(returncode=-9, response_forwarded=False)
        value["events"][2]["detail"].update(state="unknown", native_acknowledged=False)
        value["deliveries"][0]["acknowledged"] = 0
        value["reconciliation"][0]["acknowledged"] = 0
        result = oracle.verify_export(value)
        self.assertEqual(result["accepted_unique_uids"], 1)
        self.assertEqual(result["acknowledged_unique_uids"], 0)
        value["deliveries"][0]["acknowledged"] = 1
        with self.assertRaises(ValueError):
            oracle.verify_export(value)

    def test_interrupted_association_has_unknown_outcome(self):
        value = self.fixture()
        value["events"].pop()
        value["attempts"][0].update(state="unknown", result=None)
        value["deliveries"][0]["acknowledged"] = 0
        value["reconciliation"][0]["acknowledged"] = 0
        self.assertTrue(oracle.verify_export(value)["passed"])
        value["attempts"][0]["state"] = "failed"
        with self.assertRaises(ValueError):
            oracle.verify_export(value)

    def test_completed_requires_all_twelve(self):
        value = self.fixture()
        value["run"]["state"] = "completed"
        with self.assertRaises(ValueError):
            oracle.verify_export(value)

    def test_projection_event_method_and_uid_mutations(self):
        base = self.fixture()
        mutations = [
            lambda v: v["source_items"].__setitem__(1, v["source_items"][0]),
            lambda v: v["deliveries"].pop(),
            lambda v: v["events"].pop(0),
            lambda v: v["events"][2].__setitem__("sequence", 17),
            lambda v: v["receipts"][0].__setitem__("uid", v["deliveries"][1]["uid"]),
            lambda v: v["receipts"][0].__setitem__("file", "../original.dcm"),
            lambda v: v["receipts"][0]["detail"].__setitem__(
                "pixel_data_sha256", "0" * 64
            ),
            lambda v: v["reconciliation"][0].__setitem__("duplicates", 1),
            lambda v: v["attempts"][0].__setitem__("ordinal", 2),
            lambda v: v["run"]["method"].__setitem__("protocol", "changed"),
            lambda v: v["attempts"][0]["result"].__setitem__("returncode", False),
            lambda v: v["attempts"][0]["result"].__setitem__(
                "response_observed", False
            ),
        ]
        for index, mutation in enumerate(mutations):
            value = copy.deepcopy(base)
            mutation(value)
            with self.subTest(index=index):
                with self.assertRaises(ValueError):
                    oracle.verify_export(value)

    def test_authored_pixel_conflict_and_physical_tampering(self):
        value = self.fixture()
        raw = bytearray(self.raw)
        raw[self.ordered[0].pixel_offset] ^= 1
        changed = oracle.parse_dicom(bytes(raw))
        receipt = value["receipts"][0]
        receipt["classification"] = "quarantined"
        receipt["detail"].update(changed.fields, classification="quarantined")
        value["events"][1]["detail"]["classification"] = "quarantined"
        value["events"][2]["detail"]["state"] = "quarantined"
        value["attempts"][0]["state"] = "quarantined"
        value["deliveries"][0].update(accepted_file=None, acknowledged=0)
        value["reconciliation"][0].update(
            accepted_file=None, acknowledged=0, quarantined=1
        )
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            (path / "original.dcm").write_bytes(raw)
            self.assertEqual(
                oracle.verify_export(value, path)["authored_one_bit_conflicts_checked"],
                1,
            )
            (path / "original.dcm").write_bytes(self.raw)
            with self.assertRaises(ValueError):
                oracle.verify_export(value, path)

    def test_duplicate_does_not_create_second_accepted_uid(self):
        value = self.fixture()
        duplicate = copy.deepcopy(value["receipts"][0])
        duplicate.update(file="duplicate.dcm", classification="duplicate")
        duplicate["detail"]["classification"] = "duplicate"
        value["receipts"].append(duplicate)
        value["events"].append(
            {
                "sequence": 20,
                "run_id": value["run"]["id"],
                "kind": "object-reconciled",
                "detail": {
                    "file": "duplicate.dcm",
                    "uid": duplicate["uid"],
                    "classification": "duplicate",
                },
            }
        )
        value["reconciliation"][0]["duplicates"] = 1
        self.assertEqual(oracle.verify_export(value)["accepted_unique_uids"], 1)
        value["events"].insert(0, value["events"].pop())
        for index, event in enumerate(value["events"]):
            event["sequence"] = index + 1
        with self.assertRaises(ValueError):
            oracle.verify_export(value)

    def test_read_only_sql_projection(self):
        value = self.fixture()
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "test.sqlite"
            with closing(sqlite3.connect(path)) as db, db:
                db.execute(
                    "CREATE TABLE deliveries(run_id TEXT, uid TEXT, ordinal INTEGER, acknowledged INTEGER, accepted_file TEXT)"
                )
                db.executemany(
                    "INSERT INTO deliveries VALUES(?,?,?,?,?)",
                    [tuple(v.values()) for v in value["deliveries"]],
                )
            self.assertTrue(
                oracle.verify_export(value, database=path)["sql_rows_checked"]
            )
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE deliveries SET acknowledged=1 WHERE ordinal=2")
            with self.assertRaises(ValueError):
                oracle.verify_export(value, database=path)

    def test_strict_json_contract(self):
        for raw in (b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":Infinity}'):
            with self.assertRaises(ValueError):
                oracle.decode(raw)


if __name__ == "__main__":
    unittest.main()
