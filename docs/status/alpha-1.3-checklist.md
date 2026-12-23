# Alpha 1.3 checklist

Include work assigned to Alpha 1.3 by the latest decision or K-row placement, recording only the assigned part when a row spans releases.

## Packed containers

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K351](k/K351.md) container part | OPEN | no | D166 item 1 (amends D124) | Review the packed lifecycle and crash, scrub and reclaim contracts, then qualify the container layout. The payload-only layout belongs to Alpha 1.1 under D166 item 2. |

## FUSE io_uring

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K254](k/K254.md) | DECIDED | no | D115 (wave 532) | Run the mounted suites over verified io_uring and /dev/fuse, compare bytes, errno and disk state, and record both rates. |

## Observability

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K302](k/K302.md) | OPEN | no | D110 (wave 532) | Design with K303. Per-thread counters summed by the reader (efs-mgmt on a mount and a member); a test helper asserting at most N RPCs and M commits per call. |
| [K303](k/K303.md) | OPEN | no | D110 (wave 532) | Design: where the ID is made (per FUSE request, no global mutex), its size, how it rides forwarded proposals and TXN_BATCH; own IDs for background work. Generate IDs without FUSE so the isolated metadata subsystem can use them in Alpha 1.4. |
| [K304](k/K304.md) | OPEN | no | D110 (wave 532) | The record and writer: per-thread buffer flushed by its own thread to a per-process file, bounded; slow or full disk drops and counts, never blocks a call. |
| [K305](k/K305.md) | OPEN | no | D110 (wave 532) | The stage list as a page; a record at every sleep, timed wait and retry in client and member; a check that a traced call's uncovered time stays under a stated share in the mounted tests. |
| [K306](k/K306.md) | OPEN | no | D110 (wave 532) | A table: switch, what it prints, replaced by which stage or kept and why; state whether EFS_BATCH_OBS is kept or replaced, then make the removals; scripts under `scripts/evidence` that still parse old lines are fixed or marked historical. |
| [K307](k/K307.md) | OPEN | no | D110 (wave 532) | The tool with a test on a recorded fixture; clock handling across hosts (monotonic per process, anchors, stated uncertainty); a page on loading into Tempo and Grafana. |
| [K308](k/K308.md) | OPEN | no | D110 (wave 532) | A scan test failing on a shared atomic or lock; TSan on the harnesses; a rate comparison (many-thread metadata, 1 GiB write) with the rule stated first; an inventory. |

## Observability needed by alpha 1.4

[D167](decisions.md#d167--metadata-replication-investigation-in-alpha-14) schedules the investigation. The dedicated AppendEntries connection remains proposed.

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K275](k/K275.md) | OPEN | no | D110 dependency / Dec 13 placement | **Alpha 1.4 ([D192](decisions.md)).** Join the namespace operation and its waits into one end-to-end trace with K279. |
| [K279](k/K279.md) | OPEN | no | D110 dependency / Dec 13 placement | **Alpha 1.4 ([D192](decisions.md)).** Use the same K275 trace to attribute transport waits and CPU with a joined call ID. |
| [K357](k/K357.md) | OPEN | no | D113 / wave 532 | **Alpha 1.4 ([D192](decisions.md)).** Attribute Raft log and metadata-store placement by member and store before the 1.4 comparison. |

## Deferred performance

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K258](k/K258.md) | OPEN | no | D89 (wave 535) | Per-inode dirty discovery, bounded lifecycle accounting, race/fault tests and scaling evidence. |
| [K259](k/K259.md) | OPEN | no | D89 (wave 535) | Shorter measured shared critical sections, snapshot race/failure proof and ordinary-file qualification. |
| [K265](k/K265.md) | OPEN | no | D118 (wave 535) | Time enqueue-to-run, cache or pending-prefetch waits, fragment RPC service, batch completion, and wake-to-reply separately after controlling [K264](k/K264.md). |
| [K266](k/K266.md) | OPEN | no | D118 (wave 535) | Measure reply time and CPU per GiB on an unchanged metadata path, then quantify any safe reply optimization's throughput gain. |
| [K271](k/K271.md) | OPEN | no | Dec 13 row placement | Keep both scans. Count visited and foreign stage rows per applied member and measure callback CPU separately from iterator work before proposing a change. Track duplicate recovery submissions separately. |
| [K276](k/K276.md) | OPEN | no | Dec 13 row placement | **Alpha 1.4 ([D192](decisions.md)).** Count live examined/matched rows and resolves per joined rename, and time the apply span. Compare against quorum and queue intervals before attributing K275 latency to scans. |
| [K277](k/K277.md) | OPEN | no | Dec 13 row placement | For the dirty case, observe a still-unpublished same-inode mapping at the timestamp barrier and verify the exact peer mtime after drain. Clean chmod, atime and mtime routes have been measured separately. |
| [K334](k/K334.md) | OPEN | no | Dec 13 row placement | **Alpha 1.4 ([D192](decisions.md)).** A server protocol design with a safety argument: fewer sequential commits in the give-back, or a barrier accepted while the telling is owed. |
| [K336](k/K336.md) | OPEN | no | Dec 13 row placement | Remove the sleep: hold the publication until the intent is gone, or resend when it goes; not a tuning of 50 to 400 ms. |
| [K345](k/K345.md) | DECIDED | no | D123 (option B) | Review and qualify option B after the K329 cell on the K369 head. |
| [K359](k/K359.md) | OPEN | no | Dec 13 row placement | A measurement; then parallel STATUS requests with a per-member bound. |
| [K370](k/K370.md) | OPEN | no | Dec 13 row placement | Revisit after the storage and fragment redesign (alpha 1.3, user). Direction recorded, not built: keep waiting while a member answers PENDING, up to a cap. |
