# Explaining Parcel Relay

## A 45–60 second explanation

“I rebuilt a simple outbox demo into a local DICOM transfer workbench because the support role mentions imaging protocols, incident investigation and clear documentation. I used a complete public MRI phantom series from TCIA, so the files are scanner-acquired data without making a patient-data claim. DCMTK actually sends and receives the images over loopback.

“The interesting part is separating a network acknowledgement from a received file and an accepted application receipt. I deliberately drop a successful response, stop a receiver, introduce a same-UID pixel conflict, and kill a process after storage but before the database commit. SQLite tracks what is known and unknown, preserves duplicates and quarantines, and supports a safe retry. The image-led interface lets you inspect a slice, its raw pixel value, its association history and a revision-checked incident note.”

## Likely follow-ups

**Where did the data come from?**

The Cancer Imaging Archive's RIDER PHANTOM MRI collection, DOI [10.7937/k9/tcia.2015.mi4qddhu](https://doi.org/10.7937/k9/tcia.2015.mi4qddhu). I downloaded one complete 12-instance Siemens series through the public NBIA API. The exact ZIP, publisher MD5s, SOP inventory and source attribution are retained. It is a physical gel-tube phantom. Its archive “Patient” fields are not evidence of human participants.

**Did you write a DICOM implementation?**

No. Maintained DCMTK implements the sender and receiver. The source build has a recorded two-line bind-address patch so its listener stays on loopback. My bounded proxy observes PDUs and can suppress one actual C-STORE response. pydicom handles application decoding. A separate stdlib parser verifies the selected uncompressed profile independently; it is not a general DICOM library.

**Why not just compare file hashes?**

DCMTK can reserialize file metadata and sequence encodings without changing the dataset. I retain the raw file hash for evidence, compare a canonical dataset representation for acceptance, and separately record UID and pixel hashes. I do not claim that received file bytes always equal original file bytes.

**What happens when the acknowledgement disappears?**

The receiver may already have stored the object. I record the sender outcome as unknown, retry the original UID, keep both physical files and accept one logical object. That is at-least-once delivery with an idempotent application projection, not exactly-once network delivery.

**What did the crash test actually prove?**

A controlled gate held the worker after native storage but before SQLite reconciliation. The drill terminated the owned processes, checked receiver cleanup, restarted the same workspace and resumed. The export records the exact pre-kill file/receipt boundary and recovered duplicate. It does not prove power-loss durability, hospital availability or filesystem fsync guarantees.

**What prevents conflicting data from silently replacing an image?**

Acceptance is bound to the pinned source UID and complete dataset content. A deliberate one-pixel change under the same UID is quarantined. Native C-STORE success and application acceptance are shown separately. Review notes are append-only revisions with compare-and-swap, so two tabs cannot silently overwrite each other.

**How does this match the job?**

It demonstrates a reproducible incident investigation, protocol familiarity, database reconciliation, evidence preservation and an operator-facing explanation. The reference role also requires English/French support and Windows/SQL Server experience. This project does not establish those professional qualifications, customer-facing experience, HL7 integration or employer affiliation. See [the exact verified role](job-source.json).

## Useful places to open during a conversation

- [Store transactions](../relay/store.py): unique receipt projection, attempt ownership and review conflicts.
- [Native worker](../relay/worker.py) and [guardian](../relay/guardian.py): bounded owned processes and retry boundaries.
- [Independent source/oracle scope](VALIDATION.md): raw-byte checks and limitations.
- [Actual qualification](../evidence/qualification/qualification.json): recorded outcomes instead of a claimed architecture alone.

Run `python scripts/seed_demo.py --workspace .runtime/interview-demo`, then `python -m relay.server --workspace .runtime/interview-demo --port 8921` from an activated environment after building DCMTK. Demonstrate a lost-response run, then show the quarantine and recovery workflow. Describe automated tests, recorded browser actions and your own explanation separately; do not present fixtures as real operational incidents.
