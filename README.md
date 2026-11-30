# Parcel Relay

A local DICOM transfer and incident-reconciliation workbench built around a complete, scanner-acquired **12-instance physical phantom series**. DCMTK performs real C-STORE transfers between owned loopback processes. Python and SQLite retain the sender attempts, received objects, duplicate receipts, quarantine decisions and review history.

The interface is an image viewer and transfer ledger: select a spatially ordered slice, inspect an actual stored pixel, change display windowing, trace its association, and reconcile the receiver file with the sender acknowledgement. It uses bundled Public Sans and DM Mono on a dark surface.

## What it demonstrates

- An actual successful C-STORE response can be suppressed by the authored proxy. The sender retries; the receiver retains both physical files while the application accepts the SOP Instance UID once.
- A stopped native receiver causes a real connection failure. A new owned receiver accepts the retry.
- An authored one-pixel change retains the original SOP Instance UID. Native storage succeeds, but the application quarantines the conflicting dataset. An operator can document the cause and resume with the unchanged source object.
- A controlled process kill occurs after the native receiver writes a file and before the application commits its receipt. Restart reconciles the durable file and safely retransmits the uncertain attempt.
- Incident notes use a transactional revision check. Concurrent stale edits are rejected without replacing the saved note.

These are local software experiments using public physical-phantom data. They do not represent hospital integration, patient diagnosis, clinical validation, SQL Server operation, HL7 integration or production availability.

## Run locally

Python 3.13, a C++ compiler, CMake and Ninja are used. The native build is isolated under `.runtime/`; nothing is installed globally by the project.

```powershell
python -m venv .runtime/venv
.runtime/venv/Scripts/python.exe -m pip install -r requirements.txt
.runtime/venv/Scripts/python.exe scripts/bootstrap.py --cmake cmake --ninja ninja
.runtime/venv/Scripts/python.exe scripts/seed_demo.py --workspace .runtime/demo
.runtime/venv/Scripts/python.exe -m relay.server --workspace .runtime/demo --port 8921
```

On Linux, replace `.runtime/venv/Scripts/python.exe` with `.runtime/venv/bin/python`. The Windows build requires an initialized MSVC environment or explicitly supplied `--cc` and `--cxx` compiler paths. See [toolchain provenance](docs/TOOLCHAIN.md) for the exact source release, local LLVM-MinGW build and two-line listener patch.

Open `http://127.0.0.1:8921`. The four seeded runs are genuine local native transfers. Use **New transfer** to create another; **Incident note** records an explanation, and **Resume transfer** retries unresolved instances. **Export receipt** downloads the durable history; **Reconciliation** exposes the actual SQLite query and CSV result.

The UI and DICOM endpoints bind to loopback. There are no configurable remote destinations or uploads. Keep `.runtime/` to retain workspaces; a new directory creates an independent workspace.

## Data and attribution

Jackson, Edward F. (2015). *RIDER PHANTOM MRI [Data set].* The Cancer Imaging Archive. [doi:10.7937/k9/tcia.2015.mi4qddhu](https://doi.org/10.7937/k9/tcia.2015.mi4qddhu).

The selected Siemens Espree **T1 Flip = 20** series contains 12 MR objects, 512 rows × 416 columns, from a EuroSpin gel-tube physical phantom. It is a complete series, not the full collection. Archive filenames are not slice order; the viewer orders by recorded spatial position. Raw MR intensity has no claimed physical or diagnostic unit.

The exact original ZIP, publisher SOP inventory, per-object MD5/SHA256 and geometry are retained in [sources](sources/manifest.json). The collection uses [CC BY 3.0 Unported](https://creativecommons.org/licenses/by/3.0/). Windowed PNGs and deliberately modified fault objects are derivatives. See the [full attribution, policy links and downstream terms](sources/NOTICE.md). No TCIA, Intelerad or DCMTK endorsement is implied.

## Verification

[Hosted run 46344284388](https://github.com/Michaelhoang8/parcel-relay/actions/runs/46344284388) passed the Windows, Linux and Chromium jobs. Watch the [actual browser recording](evidence/ci/46344284388/chromium-workflow/browser-artifacts/recording.webm) or [MP4 copy](evidence/ci/46344284388/browser-workflow.mp4): a new native transfer, incident review, receipt download and recovered-conflict mobile views. [CI provenance](docs/CI.md) retains the original artifacts, an earlier harness failure, and the distinction between hosted physical-file checks and local exported-data checks.

```powershell
.runtime/venv/Scripts/python.exe -m unittest discover -s tests -v
.runtime/venv/Scripts/python.exe scripts/qualify.py --workspace .runtime/my-fresh-qualification --output .runtime/my-evidence
```

The qualification command requires a fresh directory. It runs the native failure scenarios, cancellation and abrupt process recovery, then retains reports, received-file ZIPs and native logs. It does not target an existing application or receiver. The independent verifier reads the original DICOM bytes without importing the application or pydicom; its scope and invocation are documented in [validation](docs/VALIDATION.md).

- [Architecture and transaction boundaries](docs/ARCHITECTURE.md)
- [Operator runbook and limits](docs/RUNBOOK.md)
- [Validation and retained evidence](docs/VALIDATION.md)
- [Job source and responsibility mapping](docs/job-source.json)
- [Conversational interview guide](docs/INTERVIEW.md)
- [Third-party notices](docs/THIRD_PARTY.md)

The reference role is Intelerad's **System Support Analyst I (830am–5pm ET Wed–Sun) – Bilingual (English/French)**, posted 23 November 2026. Its incident investigation, DICOM knowledge and documentation responsibilities informed the work. This project does not demonstrate bilingual customer support or professional employment.

## Preserved original project

The original two-SQLite-store stationery-shipment outbox demonstration is preserved under [legacy](legacy/README.md), with its source and tests. `/legacy/` exposes it through a namespaced adapter and dark presentation override. It is explicitly labelled as a fictional local exercise; it does not perform the native DICOM transfers shown in the new workbench.

## Screenshots and recording

These are actual local browser captures of the scanner-acquired phantom and native transfer workflow. The reviewer created a new same-UID pixel conflict, inspected the quarantine, recorded a note, reproduced a stale-edit rejection, and resumed the original object to reach 12 accepted UIDs. The [browser session](evidence/browser-session.json), [exact capture manifest](docs/screenshots/manifest.json) and [offline download verification](evidence/browser-offline-verification.json) preserve the evidence and capture chronology. Hosted recording is configured but has not yet run.

![Recovered transfer with all 12 phantom instances accepted](docs/screenshots/recovered-overview.jpg)

![Actual source pixel and native association receipt](docs/screenshots/pixel-inspection.jpg)

<details>
<summary>All workflow screenshots</summary>

New transfer with an explicitly authored fault:

![New native transfer configuration](docs/screenshots/new-transfer.jpg)

Initial conflict, with one application-quarantined object:

![Native storage succeeded but the pixel conflict was quarantined](docs/screenshots/conflict-overview.jpg)

![Association timing and actual C-STORE response](docs/screenshots/associations.jpg)

![Quarantine evidence for the same-UID pixel conflict](docs/screenshots/quarantine.jpg)

Saved resolution and an earlier genuine stale-note conflict:

![Saved resolved review at revision 2](docs/screenshots/incident-review.jpg)

![Stale review rejected while preserving the draft](docs/screenshots/revision-conflict.jpg)

![Final 12-row SQLite reconciliation](docs/screenshots/reconciliation.jpg)

![Source attribution, complete series and interpretation](docs/screenshots/source.jpg)

Mobile image viewer and internally scrollable association trace:

![Mobile phantom viewer](docs/screenshots/mobile.jpg)

![Mobile recovered-conflict association evidence](docs/screenshots/mobile-evidence.jpg)

Preserved fictional stationery outbox, after lost acknowledgement and duplicate retry:

![Legacy outbox with one applied receipt after retry](docs/screenshots/legacy.jpg)

</details>

Seven desktop captures precede a CSS-only mobile containment correction; five main-app captures follow it, and the legacy capture uses its separate final override. The manifest binds both exact CSS revisions. No native method or previously captured transfer receipt was relabelled.
