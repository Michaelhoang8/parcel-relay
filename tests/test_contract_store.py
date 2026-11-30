import concurrent.futures
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from relay.contract import Conflict, Rejected, canonical, decode, sha, specification
from relay.source import Catalog, ROOT, dataset
from relay.store import Store


class ContractTests(unittest.TestCase):
    def test_closed_json_and_unicode_scalar_contract(self):
        for raw in (
            b'{"a":1,"a":2}',
            b'{"a":NaN}',
            b"{}{}",
            b"\xff",
            "{}".encode("utf-16"),
        ):
            with self.subTest(raw=raw), self.assertRaises(Rejected):
                decode(raw)
        for title in ("\ud800", "line\nfeed", "del\x7f", ""):
            with self.subTest(title=repr(title)), self.assertRaises(Rejected):
                specification({"title": title, "scenario": "clean", "target": 1})
        for target in (True, 0, 13, 1.5, "1"):
            with self.assertRaises(Rejected):
                specification({"title": "Test", "scenario": "clean", "target": target})
        for scenario in ([], {}, None, "other"):
            with self.assertRaises(Rejected):
                specification({"title": "Test", "scenario": scenario, "target": 1})


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog()

    def test_complete_spatial_order_and_exact_raw_pixel_sample(self):
        self.assertEqual(
            [item["instance_number"] for item in self.catalog.items], list(range(1, 13))
        )
        self.assertNotEqual(
            [item["file"] for item in self.catalog.items],
            sorted(item["file"] for item in self.catalog.items),
        )
        ds = dataset(self.catalog.raw[self.catalog.items[3]["sop_instance_uid"]])
        offset = (255 * 416 + 201) * 2
        self.assertEqual(
            self.catalog.sample(4, 255, 201)["stored_value"],
            int.from_bytes(ds.PixelData[offset : offset + 2], "little"),
        )
        self.assertTrue(self.catalog.image(4, width=1).startswith(b"\x89PNG"))

    def test_manifest_bound_to_exact_first_read_and_no_later_source_reread(self):
        manifest = ROOT / "sources" / "manifest.json"
        original = Path.read_bytes
        calls = []

        def read(path):
            if path == manifest:
                calls.append(path)
                if len(calls) > 1:
                    return b"changed"
            return original(path)

        with patch.object(Path, "read_bytes", read):
            catalog = Catalog()
        self.assertEqual(len(calls), 1)
        with patch.object(
            Path, "read_bytes", side_effect=AssertionError("No disk reread permitted")
        ):
            self.assertEqual(
                catalog.classify(catalog.raw[catalog.items[0]["sop_instance_uid"]])[
                    "classification"
                ],
                "valid",
            )
            self.assertTrue(catalog.image(1))

    def test_same_uid_changed_pixel_and_malformed_objects_fail_closed(self):
        uid = self.catalog.items[0]["sop_instance_uid"]
        bad = self.catalog.classify(self.catalog.authored_conflict(uid))
        self.assertEqual(bad["sop_instance_uid"], uid)
        self.assertEqual(bad["classification"], "quarantined")
        self.assertNotEqual(
            bad["pixel_data_sha256"], self.catalog.by_uid[uid]["pixel_data_sha256"]
        )
        self.assertEqual(
            self.catalog.classify(b"not dicom")["classification"], "quarantined"
        )
        self.assertEqual(
            self.catalog.classify(self.catalog.raw[uid][:1000])["classification"],
            "quarantined",
        )


class StoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = Catalog()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(self.temp.name)
        self.method = {"id": "test-method"}
        self.spec = {"title": "Fixture", "scenario": "clean", "target": 4}
        self.uid = self.catalog.items[0]["sop_instance_uid"]

    def tearDown(self):
        self.temp.cleanup()

    def create(self, key="one"):
        return self.store.create(key, self.spec, self.catalog, self.method)[0]

    def claimed(self):
        ident = self.create()
        return self.store.claim(self.method)

    def receipt(self):
        return self.catalog.classify(self.catalog.raw[self.uid])

    def result(self, observed=True, forwarded=True, returncode=0):
        return {
            "response_observed": observed,
            "response_forwarded": forwarded,
            "returncode": returncode,
            "status": 0 if observed else None,
        }

    def test_concurrent_idempotency_and_changed_request_rejection(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(
                pool.map(
                    lambda _: self.store.create(
                        "same", self.spec, self.catalog, self.method
                    ),
                    range(16),
                )
            )
        self.assertEqual(len({row[0] for row in results}), 1)
        self.assertEqual(sum(not row[1] for row in results), 1)
        with self.assertRaises(Conflict):
            self.store.create(
                "same", {**self.spec, "target": 5}, self.catalog, self.method
            )
        with self.assertRaises(Conflict):
            self.store.create("same", self.spec, self.catalog, {"id": "new"})

    def test_lost_ack_accepts_once_and_retransmission_retains_duplicate(self):
        ident, token = self.claimed()
        first = self.store.begin_attempt(ident, token, self.uid, "lost-response")
        self.store.reconcile(ident, token, [("first.dcm", self.receipt())])
        self.assertEqual(
            self.store.end_attempt(
                ident, token, first, self.result(forwarded=False, returncode=1)
            ),
            "unknown",
        )
        self.assertFalse(self.store.snapshot(ident)["deliveries"][0]["acknowledged"])
        second = self.store.begin_attempt(ident, token, self.uid, "none")
        self.store.reconcile(
            ident,
            token,
            [("first.dcm", self.receipt()), ("second.dcm", self.receipt())],
        )
        self.assertEqual(
            self.store.end_attempt(ident, token, second, self.result()), "acknowledged"
        )
        snap = self.store.snapshot(ident)
        self.assertEqual(
            [row["classification"] for row in snap["receipts"]],
            ["accepted", "duplicate"],
        )
        self.assertEqual(snap["deliveries"][0]["accepted_file"], "first.dcm")

    def test_native_success_for_conflicting_pixels_does_not_accept(self):
        ident, token = self.claimed()
        attempt = self.store.begin_attempt(ident, token, self.uid, "conflicting-pixels")
        detail = self.catalog.classify(self.catalog.authored_conflict(self.uid))
        self.store.reconcile(ident, token, [("conflict.dcm", detail)])
        self.assertEqual(
            self.store.end_attempt(ident, token, attempt, self.result()), "quarantined"
        )
        self.assertIsNone(self.store.snapshot(ident)["deliveries"][0]["accepted_file"])
        self.store.finish(ident, token)
        self.assertEqual(self.store.snapshot(ident)["run"]["state"], "needs_review")

    def test_projection_and_receipt_transaction_rollback(self):
        ident, token = self.claimed()
        with self.store.connect() as db:
            db.execute(
                "CREATE TRIGGER reject_receipt BEFORE INSERT ON receipts BEGIN SELECT RAISE(ABORT,'controlled failure'); END"
            )
        with self.assertRaises(Exception):
            self.store.reconcile(ident, token, [("file.dcm", self.receipt())])
        snap = self.store.snapshot(ident)
        self.assertEqual(snap["receipts"], [])
        self.assertIsNone(snap["deliveries"][0]["accepted_file"])

    def test_owner_recovery_unknown_attempt_and_stale_generation(self):
        ident, token = self.claimed()
        attempt = self.store.begin_attempt(ident, token, self.uid, "none")
        self.store.recover()
        snap = self.store.snapshot(ident)
        self.assertEqual(snap["run"]["state"], "interrupted")
        self.assertEqual(snap["attempts"][0]["state"], "unknown")
        self.store.retry(ident, self.method)
        _, new_token = self.store.claim(self.method)
        self.assertNotEqual(token, new_token)
        with self.assertRaises(Conflict):
            self.store.reconcile(ident, token, [("old.dcm", self.receipt())])
        with self.assertRaises(Conflict):
            self.store.end_attempt(ident, new_token, attempt, self.result())

    def test_resume_obeys_same_four_run_queue_budget(self):
        ident, token = self.claimed()
        self.store.recover()
        for number in range(4):
            self.create(f"queued-{number}")
        with self.assertRaises(Conflict):
            self.store.retry(ident, self.method)
        self.assertEqual(self.store.snapshot(ident)["run"]["state"], "interrupted")

    def test_review_compare_and_swap_preserves_original(self):
        ident = self.create()
        note = {
            "revision": 0,
            "classification": "explained",
            "note": "Native response was suppressed by the authored proxy.",
        }
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(self.store.save_review, ident, note) for _ in range(2)
            ]
        self.assertEqual(sum(future.exception() is None for future in futures), 1)
        self.assertEqual(
            sum(isinstance(future.exception(), Conflict) for future in futures), 1
        )
        self.assertEqual(self.store.snapshot(ident)["run"]["note"], note["note"])

    def test_cancel_fences_new_attempts_and_terminal_publication(self):
        ident, token = self.claimed()
        self.store.cancel(ident)
        with self.assertRaises(Conflict):
            self.store.begin_attempt(ident, token, self.uid, "none")
        self.store.finish(ident, token)
        self.assertEqual(self.store.snapshot(ident)["run"]["state"], "cancelled")
        with self.assertRaises(Conflict):
            self.store.retry(ident, self.method)

    def test_reconciled_file_is_immutable(self):
        ident, token = self.claimed()
        self.store.reconcile(ident, token, [("file.dcm", self.receipt())])
        modified = {**self.receipt(), "sha256": "0" * 64}
        with self.assertRaises(Conflict):
            self.store.reconcile(ident, token, [("file.dcm", modified)])


if __name__ == "__main__":
    unittest.main()
