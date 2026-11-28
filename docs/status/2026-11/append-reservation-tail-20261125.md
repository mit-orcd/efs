# Append reservation tail — FAIL/OPEN, 2026-11-25

Purpose: isolate the preexisting append contract failure exposed during K170
qualification, separate from K170's NONAPPEND refusal fix. This is evidence
and a protocol investigation, not a qualified product fix. Soak stays stopped.

## Reproduction and identity

Product source: frozen `6c96f5458edc76b091ee23ce626094c4b10588c2`, unchanged.
The evidence commit containing this page adds only scripts and status text.
Local Darwin arm64, Apple clang 21.0.0 (`clang-2100.3.34.2`), Python 3.15.2.
Generated fixture: `cc -std=gnu11 -Wall -Wextra -Werror -pthread`.
No EFS daemon binary, mount, cluster, network transport, buffered/direct device
I/O, storage quota or remote execution. One synthetic inode, initial EOF 100,
sequential requests of 8 then 2 bytes, same modeled client, no elapsed burst
interval. Test process deadline 5 seconds; matrix case deadline 30 seconds.

From the repository root:

```
python3 scripts/evidence/append-tail/repro.py --case partial
python3 scripts/evidence/append-tail/check_baseline.py
python3 tests/test_append_reserve_budget.py
python3 tests/test_append_session_admission.py
python3 tests/test_append_failover_settle.py
```

Prerequisites: Python 3 and a C compiler (`CC` may override `cc`). The probe
reuses `tests/test_append_reserve_budget.py`, extracting actual admitted scalar
or buf wrapper, reserve loop, burst tracking and local EOF reflection. RPC,
session, publication-unit admission and store are modeled. The partial case
injects acceptance of four bytes followed by EIO; it does not reproduce a
historical physical EIO or execute production storage. The unit case injects
ENOMEM at `fuse_unit_begin` before invoking the store. No generated source,
binary, data payload or raw run output is retained: temporary directories are
removed on exit. No cleanup outside the local temporary fixture is required.

`--api scalar` selects the other real wrapper. `--case success|partial|zero|unit`
selects the injection. A probe returns 0 for the accepted-byte contract, 1 and
`FAIL/OPEN` for the observed mismatch, 2 for compiler failure. The baseline
matrix checks both the exit code and marker, so a compiler failure cannot be
mistaken for reproduction. Matrix PASS means the known failure was reproduced,
not that the product passed. An initial scalar fixture unused-helper warning
and a signed comparison warning were corrected before the final matrix run.

| Case, both wrappers | First accepted bytes | Next offset / expected | EOF / expected | Verdict |
| --- | ---: | --- | --- | --- |
| Full success | 8 | 108 / 108 | 110 / 110 | PASS control |
| Partial store, EIO | 4 | 108 / 104 | 110 / 106 | FAIL/OPEN |
| Zero-byte store, EIO | 0 | 108 / 100 | 110 / 102 | FAIL/OPEN |
| Unit admission, ENOMEM | 0 | 108 / 100 | 110 / 102 | FAIL/OPEN |

All eight observations matched. Existing reserve-budget, session-admission and
failover-settle harness controls passed locally; the latter is a modeled test,
not a failover experiment. The original supplied buf/partial reproduction also
returned FAIL/OPEN on the frozen source. No product changes or unsafe positive
short-return candidate were applied.

## Source findings and exact blockers

Graph navigation: `graphify explain client/efs_fuse.append` and
`graphify explain meta/meta_apply.append` locate the client, owner and test
catalogue. Their test edges are navigation, not runtime proof. Source inspection:

1. `src/client/efs_fuse/append.c:433` reserves before store;
   `efs_client_append_end(slot)` releases the identity before the caller learns
   the offset. The success path reflects **full reserved EOF** and pins staging.
   Both wrappers in `src/client/efs_fuse/write.c` then call `fuse_unit_begin`.
   Refusal releases the pin and stripe but does not retire the reservation.
   Store failure likewise releases them, leaving the full reserved EOF.
2. `src/meta/meta_apply/append.c` chooses `max(physical EOF, watermark)` and
   raises the watermark by full length. `efs_meta_collect_append_completion`
   with ABORTED_HOLE increases base size through the full reservation. Barrier
   retirement also preserves the frontier in base size. Existing abandon is
   hole completion, not unused-tail cancellation.
3. `src/meta/append_plan.c:1116` implements decide-once abandon with the receipt,
   session owner guard, reservation, cursor, inode and lane images in one
   transaction. A new partial retirement must retain the original identity
   until resolution, bind original length plus accepted prefix, and durably
   cache that resolution so duplicate/reordered reserve and retirement cannot
   allocate again. Current successful reserve ends that identity too early.
4. Owner retirement needs exact-image guards proving the same inode generation,
   content epoch, session, reservation identity and OPEN state, and that the
   reservation is still the last range. It must reconcile cursor/frontier,
   reservation length/state, lane barriers and receipt atomically. A later
   reservation or ordinary extension must reject or force recapture, never be
   shortened. A client truncate or cached-size subtraction cannot establish
   these predicates. Tail-only retirement is insufficient as a complete fix
   unless admission prevents successors until the short outcome is resolved,
   or an explicitly specified safe non-tail outcome exists.
5. Publication must not have exposed the unused tail before retirement. The
   existing catchup closes rows by published EOF; lowering only the watermark
   cannot revoke an old REPORT. Accepted prefix, queued PUTs, local EOF, dirty
   marks, stage pins and publication units need one coordinated lifetime.
   Reuse of an offset requires proving that old completion/publication work
   cannot affect the new reservation. Existing rows carry sequence identity,
   but the complete replay/publication path must preserve that distinction.
6. Moving `write_accept_begin` around the reserve is not a sufficient repair.
   Holding it across `append_publication_wait` can wait on a publisher which
   needs that acceptor released. Holding it across `fuse_unit_begin` conflicts
   with its synchronous REPORT on overlap-limit AGAIN: REPORT waits on the
   same pub slot. Starting it after unit admission still permits refusal after
   reservation. A proposed two-phase local admission must preallocate/check
   resources and drain prior work without holding its own publication blocker,
   then atomically install reservation ownership, unit registration and body
   acceptance. Offset-dependent overlap checks and genuine store errors remain
   to be resolved; admission alone cannot eliminate all partial failures.

## Qualification still required

No safe implementation is qualified. Required next evidence: real owner
transaction tests for zero and partial tail retirement; successor reservation
and nonappend extension races; duplicate/late reserve, retire and completion;
receipt ACK lifetime; session fence and old-session retry; truncate generation
and content-epoch change; lost reply and crash before/after commit/participant
resolution; stale REPORT and queued PUT ordering. Client tests must exercise
real store accounting, unit-overlap synchronous REPORT, publication handoff,
pin/stripe cleanup and both wrappers. Then fresh-format local/distributed and
mounted validation, subject to the parent's remote allocation. No backward
compatibility or mixed-build support is required.

Historical EIO cause, real owner failover, mounted contract and physical storage
failure are NOTRUN here. Reproduction/evidence are ready for review; product
fix and release acceptance remain OPEN. Parent owns integration/deployment;
this branch does not merge, push, restart soak or change other processes.
