"""Retained browser evidence must fail closed when downloaded artifacts change."""

import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from verify_browser_exports import verify  # noqa: E402


class BrowserEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        for name in (
            "browser-conflict.json",
            "browser-recovered.json",
            "browser-conflict-received.zip",
            "browser-recovered-received.zip",
            "browser-reconciliation.csv",
        ):
            shutil.copyfile(ROOT / "evidence" / name, self.folder / name)
        (self.folder / "qualification").mkdir()
        shutil.copyfile(
            ROOT / "evidence/qualification/qualification.json",
            self.folder / "qualification/qualification.json",
        )

    def test_exact_browser_downloads_and_received_bytes_replay(self):
        report = verify(self.folder)
        self.assertEqual(report["csv_rows_exact"], 12)
        self.assertEqual(
            [case["physical_received_files_checked"] for case in report["cases"]],
            [12, 13],
        )
        self.assertTrue(all(not case["sql_rows_checked"] for case in report["cases"]))

    def test_changed_csv_is_rejected(self):
        path = self.folder / "browser-reconciliation.csv"
        path.write_bytes(
            path.read_bytes().replace(b"Confirmed", b"Changed") + b"invented\n"
        )
        with self.assertRaisesRegex(ValueError, "CSV differs"):
            verify(self.folder)

    def test_missing_received_member_is_rejected(self):
        path = self.folder / "browser-recovered-received.zip"
        with zipfile.ZipFile(path) as archive:
            members = [(name, archive.read(name)) for name in archive.namelist()][1:]
        with zipfile.ZipFile(path, "w") as archive:
            for name, raw in members:
                archive.writestr(name, raw)
        with self.assertRaisesRegex(ValueError, "inventory differs"):
            verify(self.folder)

    def test_relabelled_method_is_rejected(self):
        path = self.folder / "browser-recovered.json"
        value = json.loads(path.read_bytes())
        value["run"]["method"]["id"] = "0" * 64
        path.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "qualified method"):
            verify(self.folder)

    def test_wrong_review_revision_is_rejected(self):
        path = self.folder / "browser-recovered.json"
        value = json.loads(path.read_bytes())
        value["reviews"][-1]["revision"] = 3
        path.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "review revisions"):
            verify(self.folder)


if __name__ == "__main__":
    unittest.main()
