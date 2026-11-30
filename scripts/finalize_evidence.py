"""Verify source-bound retained evidence, local links and exact publish inventory."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import unquote

from PIL import Image
from verify_browser_exports import verify as verify_browser
from verify_qualification import verify

ROOT = Path(__file__).resolve().parents[1]
SKIP = {
    ".git",
    ".runtime",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "data",
}
REPORT = ROOT / "evidence" / "inventory.json"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-pending-browser", action="store_true")
    args = parser.parse_args()
    qualification = json.loads(
        (ROOT / "evidence/qualification/qualification.json").read_bytes()
    )
    expected = {
        path.relative_to(ROOT).as_posix() for path in (ROOT / "relay").glob("*.py")
    } | {"requirements.txt"}
    if set(qualification["method"]["sources"]) != expected:
        raise ValueError("Qualified implementation inventory differs")
    for path, digest in qualification["method"]["sources"].items():
        if sha((ROOT / path).read_bytes()) != digest:
            raise ValueError(f"Qualified implementation changed: {path}")
    independent = verify(ROOT / "evidence/qualification")
    recorded = json.loads(
        (ROOT / "evidence/independent-qualification.json").read_bytes()
    )
    if independent != recorded:
        raise ValueError("Retained independent report differs from fresh verification")
    browser = ROOT / "docs/screenshots/manifest.json"
    if not browser.exists() and not args.allow_pending_browser:
        raise ValueError("Actual browser screenshot manifest is not yet present")
    screenshots_checked = 0
    if browser.exists():
        manifest = json.loads(browser.read_bytes())
        expected_screenshots = {path.name for path in browser.parent.glob("*.jpg")}
        if {
            capture["file"] for capture in manifest["captures"]
        } != expected_screenshots:
            raise ValueError("Screenshot manifest inventory differs")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for capture in manifest["captures"]:
            if Path(capture["file"]).name != capture["file"]:
                raise ValueError("Unsafe screenshot path")
            path = browser.parent / capture["file"]
            raw = path.read_bytes()
            with Image.open(path) as picture:
                dimensions = list(picture.size)
            if (
                sha(raw) != capture["sha256"]
                or len(raw) != capture["bytes"]
                or dimensions != capture["dimensions_px"]
            ):
                raise ValueError(f"Screenshot bytes or dimensions changed: {path.name}")
            if f"](docs/screenshots/{path.name})" not in readme:
                raise ValueError(f"README does not embed screenshot: {path.name}")
            screenshots_checked += 1
        for path, digest in manifest["source_bindings"].items():
            if sha((ROOT / path).read_bytes()) != digest:
                raise ValueError(f"Screenshot source binding changed: {path}")
        fresh_browser = verify_browser(ROOT / "evidence")
        retained_browser = json.loads(
            (ROOT / "evidence/browser-offline-verification.json").read_bytes()
        )
        if fresh_browser != retained_browser:
            raise ValueError("Browser offline verification differs from fresh replay")
        session = json.loads((ROOT / "evidence/browser-session.json").read_bytes())
        for path, digest in session["artifacts"].items():
            if sha((ROOT / path).read_bytes()) != digest:
                raise ValueError(f"Browser-session artifact changed: {path}")
    files = []
    links = 0
    images = 0
    for directory, folders, names in os.walk(ROOT):
        folders[:] = sorted(folder for folder in folders if folder not in SKIP)
        for name in sorted(names):
            path = Path(directory) / name
            if path == REPORT or path.suffix in (".pyc", ".sqlite3", ".sqlite", ".db"):
                continue
            raw = path.read_bytes()
            relative = path.relative_to(ROOT).as_posix()
            files.append({"path": relative, "bytes": len(raw), "sha256": sha(raw)})
            if path.suffix == ".md":
                text = raw.decode("utf-8")
                if "\ufffd" in text or "Ã" in text or "Â·" in text:
                    raise ValueError(f"Possible corrupted text: {relative}")
                for target in re.findall(r"\]\(([^)]+)\)", text):
                    target = target.strip().split(' "', 1)[0]
                    if "://" in target or target.startswith(("#", "mailto:")):
                        continue
                    local = unquote(target.split("#", 1)[0])
                    if local and not (path.parent / local).resolve().exists():
                        raise ValueError(
                            f"Broken local Markdown link in {relative}: {target}"
                        )
                    links += 1
                images += len(re.findall(r"!\[[^]]*\]\(", text))
    result = {
        "schema": 1,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "qualified_method": qualification["method"]["id"],
        "native_cases_verified": len(independent["cases"]),
        "physical_receipt_checks": sum(
            case["physical_received_files_checked"] for case in independent["cases"]
        ),
        "browser_manifest_present": browser.exists(),
        "browser_screenshots_checked": screenshots_checked,
        "markdown_links_checked": links,
        "markdown_image_embeds": images,
        "file_count": len(files),
        "files": files,
        "scope": "Exact current publishable file bytes, source-bound retained native qualification and independent raw-file/event replay. Git publication and hosted CI are separate actions.",
    }
    REPORT.write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(json.dumps({key: value for key, value in result.items() if key != "files"}))


if __name__ == "__main__":
    main()
