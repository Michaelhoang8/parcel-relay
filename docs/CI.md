# Hosted verification

## First hosted execution

[Run 46343450913](https://github.com/Michaelhoang8/parcel-relay/actions/runs/46343450913) at `edb23d2ce8a8177a5184bd42afb34e28da95ef5c` passed both Windows and Ubuntu native jobs. Each built DCMTK, ran the tests, executed seven retained qualification snapshots and independently verified the received files. A fresh [local replay of those original hosted artifacts](../evidence/ci/46343450913/native-recheck.json) also passes. [Run metadata](../evidence/ci/46343450913/run.json) and [the original-file manifest](../evidence/ci/46343450913/manifest.json) preserve all three verified artifact ZIP contents.

The Chromium job built DCMTK and seeded four real native scenarios, then stopped before submitting a new transfer. Its exact label-text locator did not match the scenario label containing its nested select options. The [failure screenshot](../evidence/ci/46343450913/chromium-workflow/browser-artifacts/failure.png), trace and partial recording are retained as failure evidence. The harness now selects all three dropdowns by their combobox roles and accessible names, matching the controls used successfully in the local CUA review. Application code, native qualification and screenshot bindings are unchanged. A successful complete hosted browser run is still pending.

[The workflow](../.github/workflows/test.yml) defines two native jobs (Windows and Ubuntu 24.04) and one Ubuntu 24.04 Chromium job. Each native job builds pinned DCMTK source, runs the current and preserved legacy tests, verifies the retained qualification, executes new local native fault/recovery cases, and independently verifies those new artifacts.

The browser job uses Playwright 1.58.0 with a genuine Chromium recording, trace and screenshots. It creates a new transfer through the UI, observes a real lost-response/retry case, saves an incident review, downloads the native receipt, and independently compares it with received DICOM bytes and read-only SQLite rows. It also checks that terminal actions stay hidden and the PDU details remain open across polling. It resumes the seeded pixel-conflict run, then verifies mobile document and child containment across Associations, Reconciliation and Quarantine, including the long fault label and full five-item association trace. Trace scrolling remains local to that region.

`scripts/verify_browser.py` refuses execution unless `CI=true`; it has not been run locally. Local visual review uses the parent's CUA session. Hosted artifacts are uploaded with hidden-file inclusion because their owned output directories are under `.runtime/`.

At initial source handoff, hosted execution is pending publication. Do not read the configured workflow or local qualification as a successful hosted run. Actual commit/run IDs, results and recording links are added after retrieval from completed CI.
