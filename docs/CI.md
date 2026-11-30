# Hosted verification

[The workflow](../.github/workflows/test.yml) defines two native jobs (Windows and Ubuntu 24.04) and one Ubuntu 24.04 Chromium job. Each native job builds pinned DCMTK source, runs the current and preserved legacy tests, verifies the retained qualification, executes new local native fault/recovery cases, and independently verifies those new artifacts.

The browser job uses Playwright 1.58.0 with a genuine Chromium recording, trace and screenshots. It creates a new transfer through the UI, observes a real lost-response/retry case, saves an incident review, downloads the native receipt, and independently compares it with received DICOM bytes and read-only SQLite rows. It also checks that terminal actions stay hidden and the PDU details remain open across polling. It resumes the seeded pixel-conflict run, then verifies mobile document and child containment across Associations, Reconciliation and Quarantine, including the long fault label and full five-item association trace. Trace scrolling remains local to that region.

`scripts/verify_browser.py` refuses execution unless `CI=true`; it has not been run locally. Local visual review uses the parent's CUA session. Hosted artifacts are uploaded with hidden-file inclusion because their owned output directories are under `.runtime/`.

At initial source handoff, hosted execution is pending publication. Do not read the configured workflow or local qualification as a successful hosted run. Actual commit/run IDs, results and recording links are added after retrieval from completed CI.
