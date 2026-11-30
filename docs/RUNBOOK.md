# Operator runbook

## Review a transfer

Choose a run from **Transfer history**. Select a slice in the filmstrip or instance ledger; Up/Down keys change the source slice when focus is outside an input/dialog. The image is always the pinned original, even if a received derivative was quarantined. Select a pixel to see its stored unsigned integer and little-endian bytes. Window controls alter the PNG preview only.

In **Associations**, inspect the native exit, observed C-STORE status and forwarding decision. The compact timeline shows association/release commands and the C-STORE response; the expandable trace retains every recorded PDU metadata entry, including data-fragment lengths. Payload bytes are not captured by the observer. Elapsed times are local observer timings, not diagnostic network benchmarks.

In **Reconciliation**, the SQLite result joins each source UID to its accepted file, acknowledgement, attempt count, duplicates and quarantines. Download the CSV or full receipt JSON. The full export rechecks the bytes of every previously reconciled physical file before returning it.

## Resolve a same-UID conflict

1. Create a transfer with **Change one pixel under the same SOP Instance UID**.
2. When it reaches **Review required**, inspect **Quarantine** and the selected instance's native response. Native success did not imply application acceptance.
3. Open **Incident note**. Record that the fault is an authored derivative and that the unchanged source will be retransmitted.
4. Choose **Resume transfer**. Only unresolved instances are retried. The original object becomes accepted; the earlier quarantine remains evidence.
5. Save a resolved note at the current revision. A stale revision returns a conflict and leaves the form contents available for comparison. **Reload saved note** explicitly replaces the draft with the latest saved note.

## Recovery and cleanup

An interrupted run does not silently become successful. Restart the same `--workspace`, inspect its retained files/attempts, then resume. Never edit `relay.sqlite` or incoming files to make a run pass. Export rejects changed receipt bytes.

Ctrl+C stops the HTTP owner and closes owned worker pipes. Guardians terminate/reap native processes. The run data remains on disk. There is no automatic removal of unrelated processes, containers, files or old workspaces.

Native logs are under `.runtime/<workspace>/runs/<id>/attempts/<attempt>/sender.log` and `receiver/receiver.log`. They contain public phantom identifiers and local test process details, not production patient or account information. `worker.log` records application execution failures. A source/method change requires a restart; an old run remains bound to its captured method, and cannot be resumed under a different method.

The service accepts only loopback Host/Origin values, fixed source images and fixed native flags. This does not provide authentication, TLS, hostile-local-user isolation, arbitrary file upload, a production PACS, a DICOM conformance statement or clinical certification. Do not point it at clinical systems or add patient data without an entirely different governance and security design.
