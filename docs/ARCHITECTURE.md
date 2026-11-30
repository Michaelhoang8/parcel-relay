# Architecture

The application uses one local workspace owner, one serial worker, and one native sender at a time. The source series is accepted from exact verified ZIP bytes in memory. It is never reconstructed from a mutable extracted cache. The source manifest identity hashes the same bytes that were parsed.

```mermaid
flowchart LR
    UI[Local browser] --> API[Python HTTP service]
    API --> DB[(SQLite run and receipt ledger)]
    API --> W[Owned worker]
    W --> SCU[DCMTK storescu]
    SCU --> P[Loopback PDU observer / authored fault]
    P --> SCP[DCMTK storescp]
    SCP --> F[Unique physical received files]
    W --> F
    W --> DB
```

## Three separate facts

1. **Native response:** the proxy observes a C-STORE-RSP command, its status and whether the response was forwarded. An acknowledgement also requires `storescu` exit code zero. TCP success alone is insufficient.
2. **Physical file:** `storescp +uf +B` retains a distinct file for every received object. It may reserialize Part 10 file metadata and sequence encodings. Full received-file hashes therefore need not equal source-file hashes.
3. **Application acceptance:** pydicom decodes the bounded uncompressed MR profile. The complete canonical dataset representation, excluding Part 10 file metadata, must match the selected source object. Pixel Data and key UID/profile hashes are also recorded. The accepted projection is unique by `(run_id, SOPInstanceUID)`; every physical duplicate remains a separate receipt.

An invalid object or same-UID content conflict is quarantined. No existing accepted file is overwritten. This is an application policy for a fixed public series, not a general DICOM conformance claim.

## Commit boundaries

`Store.create` binds an idempotency key to the exact specification, source identity and implementation identity. It inserts the run, all 12 selected deliveries and the initial event in one `BEGIN IMMEDIATE` transaction.

The worker claims a fresh token. Every worker mutation checks the token and running state. A received-file receipt, unique accepted-UID projection and corresponding event commit together. The attempt's acknowledgement commits afterward. If the process dies between those transactions, retransmission is safe: the valid file becomes a physical duplicate and the original accepted projection remains unchanged.

On startup, interrupted running attempts become **unknown**, not rejected. The run requires an explicit resume. Resume scans retained files before sending unresolved instances. A native success that was never recorded in SQLite is not retroactively invented as a sender acknowledgement.

Completion requires every selected UID to have both an accepted file and a confirmed sender acknowledgement. A cancelled run remains cancelled even if an in-flight object was already received. Receipt evidence is retained; cancellation does not undo native storage.

## Ownership and bounds

- One OS lifetime lock protects a workspace before startup recovery. A second owner fails without rewriting jobs.
- At most four queued/running runs; 100 retained runs per workspace; 12 source objects per run; five attempts per object; 60 physical files and 500 audit events per run.
- A serial worker owns native sender/receiver guardians through private stdin pipes. Guardians use unbuffered `os.read` for parent EOF, then terminate and reap their native child. Native children receive `DEVNULL` stdin.
- Native sender deadline: 12 seconds; outer sender guardian wait: 16 seconds. Receiver lifetime: 180 seconds; service worker budget: 150 seconds. All cleanup targets only owned handles/PIDs.
- The PDU observer accepts one loopback association, bounds individual PDUs at 1 MiB and command data at 64 KiB, and limits trace entries. It does not implement C-STORE or negotiate private storage semantics.
- HTTP has 16 admission slots, a two-second idle header timeout, a three-second absolute header deadline, and a two-second absolute 8 KiB JSON-body deadline.

These are application work bounds, not a cap on total operating-system memory, disk cache or the Python/C++ runtime. Source inputs, workspace files and the native build directory are trusted local files. This is not a sandbox against a hostile user concurrently replacing files or symlinks.

## Failure fixtures

The data is real publisher data. The faults are authored:

- **Lost response:** a real successful response is observed, suppressed before forwarding, and the connection is closed. The receiver has a file; the sender cannot confirm the outcome.
- **Receiver offline:** the owned native receiver is stopped for one attempted association. The proxy cannot connect; a new receiver is started before retry.
- **Conflicting pixels:** one low bit in the first stored pixel is flipped while retaining the original UID. The original ZIP remains untouched. Native transfer can succeed while application acceptance fails.
- **Process kill:** a CLI-only gate pauses after actual native storage and before receipt reconciliation. The controlled worker and owner are terminated, the native receiver exits through parent EOF, and a new owner resumes the retained workspace.

The process-kill drill is not power-loss, kernel-crash, fsync, PACS durability or clinical-system testing. The transport may deliver more than once. Only the demonstrated application projection is idempotent.
