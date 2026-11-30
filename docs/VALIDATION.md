# Validation scope

The retained native qualification was executed locally on Windows with the source-built DCMTK 3.7.1 tools. The selected data is public scanner-acquired physical-phantom data; the failure schedules, altered pixel, cancellation and process kill are authored tests.

## Native evidence

[qualification.json](../evidence/qualification/qualification.json) binds the source implementation and actual native binary hashes. Each case retains an export, exact physical received-file ZIP and native-log ZIP. [The independent qualification report](../evidence/independent-qualification.json) replays all seven retained case snapshots and checks 75 physical receipt files. These snapshots include before/after views of the same conflict run; 75 checks are not 75 independent source acquisitions.

| Case | Native attempts | Physical files | Accepted / ACKed UIDs | Outcome |
| --- | ---: | ---: | ---: | --- |
| Clean | 12 | 12 | 12 / 12 | Complete |
| Suppressed successful response | 13 | 13 | 12 / 12 | Unknown first outcome, retry, one valid duplicate |
| Receiver offline | 13 | 12 | 12 / 12 | Actual failed connection, receiver restart, retry |
| Same-UID pixel conflict | 12 | 12 | 11 / 11 | One quarantined object; review required |
| Conflict resolved | 13 | 13 | 12 / 12 | Original object retransmitted; quarantine retained |
| Cancellation | 1 | 0 | 0 / 0 | Cancelled before a physical receipt in this captured run |
| Process-kill recovery | 13 | 13 | 12 / 12 | One stored/unreconciled object at kill; duplicate after resume |

Cancellation timing can produce a received object in another run; the contract preserves that evidence while keeping the run cancelled. The qualification asserts cancellation and no running attempt, not a universal zero-file result.

The kill marker records one physical file and zero SQLite receipts before termination. The native receiver then exits through its owned pipe guardian and the loopback port closes. Restart marks the interrupted attempt unknown and resumes from the retained workspace. This is process-crash recovery, not power-loss or production PACS testing.

## Independent verification

`scripts/verify_transfer.py` uses only the Python standard library. It parses the selected Part 10 / Explicit VR Little Endian profile, including nested defined/undefined-length sequences and items. It checks publisher ZIP/MD5/SHA256, complete SOP membership, UID/geometry/pixel fields and raw received-file hashes. It independently derives accepted UIDs, duplicates, ACKs and reconciliation rows from events. Optional `--database` compares the exact delivery projection using a read-only SQLite connection.

```powershell
python scripts/verify_qualification.py --folder evidence/qualification --report .runtime/rechecked-qualification.json
python scripts/verify_transfer.py --export evidence/qualification/lost-response.json --report .runtime/logical-replay.json
python scripts/verify_browser_exports.py --report .runtime/rechecked-browser.json
```

The second command checks source and logical export consistency only. To claim received-byte validation, supply `--received` with the directory containing the exact receipt filenames. The qualification wrapper verifies each retained ZIP inventory/hash and supplies its extracted bytes to the oracle.

The oracle intentionally does not recompute pydicom's complete `semantic_sha256`. Its closed fixture scope independently proves original UID/pixel agreement and the exact authored first-pixel XOR-one conflict; arbitrary metadata-only quarantine requires broader independent validation. It is not a general DICOM or clinical validator.

## Tests and peer reviews

The current suite contains 20 application/source/transaction/actual-HTTP/ownership checks, 13 independent-oracle checks and five browser-artifact replay checks. It covers concurrent idempotent creation, changed-input rejection, transactional rollback, stale worker tokens, cancellation, retry queue limits, review conflicts, exact source-byte ownership, immutable receipt files, actual idle/dripped-header cleanup, absolute body deadlines, malformed source parsing and controlled setup failure cleanup. Oracle mutations include UID/pixel tampering, incomplete completion, invented ACKs, duplicate accepted UIDs and sequence parsing boundaries. Browser-artifact tests reject altered CSV rows, incomplete receiver archives, relabelled methods and wrong review revisions.

[Source review](../evidence/source-review.json) independently decoded the retained source set and checked its public licence and metadata. The [independent lifecycle review](../evidence/lifecycle-review.json) records four resolved source-level findings and its exact reviewed hashes; it does not claim execution of the native transfer tests.

The 10 original tests under `legacy/tests` also passed and remain separate from the 38 current checks. They exercise the fictional two-store outbox demonstration.

## Browser and CI

The parent reviewer executed the local browser workflow through the actual UI. Run `db484bee39aa4e1abedbf1ab9b98cf62` initially retained 11 accepted objects and one same-UID pixel conflict. A genuine concurrent review save produced a 409 without losing the stale draft. After the operator saved the resolution and resumed, the same run retained 12 accepted/acknowledged UIDs, 13 physical receipts and two review revisions.

[The original browser check](../evidence/browser-independent.json) compared the final 12 delivery rows with read-only live SQLite and the native downloaded CSV. [The durable offline verifier](../scripts/verify_browser_exports.py) independently replays both exact JSON downloads and retained receiver ZIPs without requiring the original workspace: 12 historical plus 13 final physical checks, not 25 independent sources. It checks the exact CSV, history continuity and raw source pixel at row 256, column 208: value 599, little-endian bytes `57 02`. The [offline result](../evidence/browser-offline-verification.json) binds all five retained download/archive files and the verifier source.

The [13-capture manifest](screenshots/manifest.json) records exact JPEG hashes/dimensions and the before/after CSS-only containment correction. The main mobile document measured 375 pixels wide with no page overflow; long native traces scroll within their own region. The legacy screenshot documents its separate fictional lost-acknowledgement retry. [Session scope](../evidence/browser-session.json) distinguishes the main tab's empty console log from the separate stale-conflict tab, whose final console was not collected.

Hosted Playwright recording is configured only for CI. No local Playwright run or invented browser recording is claimed. Its authored regression exercises a recovered conflict on mobile across Associations, Reconciliation and Quarantine; it is not reported as executed until hosted CI completes.

The workflow builds and executes actual native cases on Windows and Ubuntu 24.04, then runs a dedicated Ubuntu Chromium workflow. Hosted results are reported only after their actual run completes. Local evidence is not relabelled as hosted execution.
