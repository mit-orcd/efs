# K389 · pin-only abort on the times branch

Run `python3 -B scripts/evidence/k389/run.py` from the repository root.
This opt-in [driver](run.py) needs Git with local commit
`546faae330c1667bed99b148f196246199818a05`, tar, Python 3.9+ and
a GNU C11 compiler with pthreads. It archives only the pinned inputs into
a temporary directory, prints the compiler command and binary digest,
and removes the scratch directory on exit. No fetch, server or mount is needed.

[The native test](retry.c) includes the archived publication fixture with
its main renamed. The driver runs the [replay matrix](replay.inc) and original suite in separate
processes. It then runs eight cases, each with its own memory KV. The compiler
deadline is 120 seconds and the replay matrix has 90 seconds. The suite and eight-case process each have 30 seconds.

Exit 1 preserves the native failure only when all eight rows match and
the only failures are the two sequence-7 republications. Treat exit 2 as
a driver error or a different result. This historical reproducer never
declares the current checkout fixed.

Each case pins transaction 80, decides ABORT, resolves both shards, retires
the transaction and retries the same tickets under ID 81. The contention
case first gets BUSY on both chunk prepares and removes the blockers after
retirement. Each staged ticket must record aborted sequence 7. Unstaged
tickets must report zero. No generation may change before commit.

| Original stages | Sequence 7 accepted | Both published at 7 | Both published at 9 |
|---|---|---|---|
| None | Both | Yes | Yes |
| Chunk 0 | Chunk 1 only | No | Yes |
| Both | Neither | No | Yes |
| None after two BUSY replies | Both | Yes | Yes |

The pin records ownership. This experiment supplies the original sequence
and ticket identities from the fixture. It cannot establish that a host
can reach this order or that a client discarded data. It makes no policy
decision about which tickets an abort should fence.

## Local evidence · tracker 364 and 211/938

**FAIL** on the pinned source above, driver commit
`8886e221192bcfa250486f42b0586c4f6233a23e` based on
`3ab6311242b6c7a98c6055b694b134be329a0442`. The command above on
macOS 27.2.1 arm64, Python 3.15.2 and Apple Clang 21 at -O0 produced the
table above. Original suite PASS, eight rows checked, zero control failures,
two republications, native and driver exit 1. The verified binary SHA-256
was `c803c79096e26f970238bce88d270af2d3aabfbcf2878ce3b4b226fff9e09d8b`.
A preliminary build had a different binary digest and identical diagnostics
and outcomes. Bitwise reproducibility is unverified.

The pinned KV dispatch links storage support. Only the memory backend was
opened. Clang reported two existing Darwin qsort_r warnings in
src/kv/kv_snap.c, a null comparator at 385 and incompatible pointer at 387.
This run provides no snapshot coverage. Linux, live scheduling, client
discard, durability and reachability are NOTRUN.

Raw local evidence in `/Users/mike/Documents/Codex/2026-12-14/you-are-codex-4-task-measure/work/k389-retry`

- verify.log SHA-256 `848483ec9e839b6932d640281ee0a5c90e59bedc51e656d0cd8daf613af39f0b`
- guard.log SHA-256 `026a0fa93afe2bd828bde191daa639e223056e02c30357fd34dbbbfcabecf42d`

The separate exit-handler check used Python unittest.mock.patch on
subprocess.run with side_effect set in turn to CalledProcessError(1,
['./retry', 'suite']) and TimeoutExpired(['cc'], 120). Running the driver
with runpy.run_path and run_name='__main__' raised SystemExit(2) for both.
These are synthetic exceptions, not observed suite or compiler failures.

## Retained decisions versus first packing · tracker 364/1387

Run the same command above. On driver `9945eb690788b221703aa16d6b3cbde407fc2bd3`
from `43f8a5fa297da0fbf17b216738cfbdc17923d6b1`, the pinned times source,
machine and flags above produced the following results. All 48 replay
checks passed. The original suite passed. The eight historical cases
still produced exactly two failures and exit 1, including no failures
among the four sequence-9 controls.

Each column below uses independent memory KVs. Both unstaged histories
(no chunk attempts, or two BUSY replies before pin) gave identical results.
COMMIT means both mappings changed after successful DECIDE and resolution.
All other cells retained both old generations.

| Original decision | Same ID, old time | Same ID, fresh time | Other ID, old time | Other ID, fresh time |
|---|---|---|---|---|
| Live ABORT | PROTO | PROTO | COMMIT | COMMIT |
| Retired ABORT | PROTO | PROTO | COMMIT | COMMIT |
| Reclaimed | STALE | COMMIT | STALE | COMMIT |

Across the two histories this gives 12 commits, 8 conflicts and 4 stale
refusals. For one original stage only chunk 1 prepared. With two stages
neither prepared. These 24 incomplete sets skipped DECIDE. No refusal
was followed by COMMIT resolution. The test checks admitted tickets and
aborted-sequence high-water marks before retry. Only staged tickets carry
7 and reject sequence 7 (pub_stage.c lines 716–727 and 814–843).

The original ID uses fixture tag 80 and the independent ID 81, both with
the same mint time. The old arm preserves record time and stamp. Fresh
packing changes member time and stamp and supplies that time to the pin
and DECIDE. A distinct ID alone does not clear the floor. The fixture
uses synthetic replicated timestamps. Two unrelated RETIRE scans at
retirement plus EFS_TXN_DECISION_RETAIN_NS minus one nanosecond and at
the boundary verify tombstone presence then absence, the stored floor
equal to the old birth, and STALE before refreshing any birth notes.
There is no manual decision deletion or wall-clock change.

The independent receipt control uses efs_receipt_run with a fixed session
and publication sequence 3 (single-unit report sequence 7). A proposed
BUSY leaves UNKNOWN. An independent arrival runs again without eviction.
After OK the third arrival replays without execution. The callback models
outcomes. No host REPORT was executed. Pending joins and receipt queries
do not establish an independent run. At the pin, raft_host.c lines
31212–31244 exclude member time and stamp from the transaction hash,
31348 and 31527 carry member birth, and 33479–33483 gate execution on
the receipt. The IDs here are fixture inputs, not a host hash calculation.
Host ordering, session and delegation races, routing, actual delayed arrival,
discard and data loss remain unproved. D128 and the complete ticket-set
design in 325/1237 remain open. No policy change.

Local raw log `/Users/mike/Documents/Codex/2026-12-14/you-are-codex-4-task-measure/work/k389-replay/verify.log`
has SHA-256 `1d13c4af73d68be4f6aea75e2c07b9ece0b684e09e2560a381b2c25df46bb127`.
Binary SHA-256 `bc9f9867c34114bf2366a0f4b7662e7b9a5848c8311fbfee6271a5f67ed04884`.
Same two Darwin snapshot warnings. Linux and live tests NOTRUN.
