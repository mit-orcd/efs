# txnbatch piece 4: create by transaction proposes its PREPAREs in rounds (Dec 4)

This is piece 4 of 4 of the coordinator's serial-wait review: `host_hashed_create_txn`, which `create(2)`, `mknod(2)`
and `symlink(2)` reach for a HASHED or SPLITTING parent, a first lane use, or an expiry birth. It is performance work,
not an alpha gate. Per the coordinator's narrowed go, only the PREPARE phase is batched. The ancestor walk's quorum
reads (`host_expiry_collect`, one per folder) stay as on devel; the coordinator records them as owed in the K row.

**Verdict: PASS.**

- **Count:** 0 serial PREPARE waits, from 6 to 130. One batch wait per round of up to 32 references. The quorum reads
  are pinned to devel's, per case.
- **Behaviour:** the mounted tests on intel1 pass, and so does the new driver's O_EXCL race of two mounts.
- **Timing:** `open(O_CREAT|O_EXCL)` medians on intel1 fall from 25.6 to 16.4 ms in a HASHED directory, from 27.9 to
  12.8 ms for a birth in the policy's folder, and from 105.6 to 36.0 ms 20 folders below it. mkdir, the control, is
  unchanged.
- **Stack frames:** the new helper has a provisional row. The caller's frame grows by 304 bytes, the helper's argument
  struct, and its row is unchanged. `host_create_ex` is unchanged.

**Tested source:** branch `claude/txn-prepare-batch-680920`, `src/` at `da8cd0697`.
- The tests at `d7a081396` (the review follow-ups below) and the commit carrying this page change no line under `src/`.
- That commit changes the frame row, the budget notes and the driver (the split knob; see Timing).

**Baseline:** the intel1 tree `head2`, whose `src/` is devel `c6440f028`'s, which has the same
`src/server/raft_host.c` as devel `f27326313`.

**Host:** intel1 (8 cores, gcc 14.3.1, Python 3.12, TCP, buffered I/O). amd has been unreachable since about 03:15 on
Dec 4.

## What changed (`src/server/raft_host.c`)

- **New:** `#define HOST_CREATE_REFS 32` and `struct host_create_prep`. The struct holds the caller's locals by
  pointer: the birth, the parts, the row, `q`, the name, the shards and anchors, the fence and old-key versions, the
  pending value, the keys and values with their lengths, and `hint`. Also new is `struct host_create_round`, which
  holds the cohort, 32 references and their count.
- **New:** `host_create_room(c, w, need)` (ruling C: a second small helper with a comment that it mirrors
  `host_rename_room`; piece 2's text is not touched). When `need` more references do not fit, it ends the cohort, waits
  for the round and begins a new cohort.
- **New:** `__attribute__((noinline)) static int host_create_txn_prepare(const struct host_create_prep *)`.
  - It runs devel's loop over the parts, with the same steps in the same order, each with a reference.
    - The birth's sources: a GUARD on each folder's `pver`, then its policy value.
    - The fence GUARD, the expiry record on the dentry shard, and the index on its anchor.
    - The parent delta and the K189 old-key GUARD.
    - On the dentry shard: the pending GUARD_VALUE, the dentry, the inode EXCL, the symlink target, the alloc, the
      dseq bump, the lane stamp, the lease EXCL, and the op-id.
  - It ends the cohort and waits once for the last round.
  - **Room (ruling D):** each helper call proposes at most one entry (the comment says so per helper), so each step
    calls `host_create_room(c, &w, 1)` first.
  - A refused or failed round stops the phase: the helper returns the error, and the caller drops every part by txid
    and never DECIDEs. The STALE → BUSY (birth) and STALE → AGAIN (fence) mappings stay in the caller, unchanged.
  - **Op-id (ruling F):** under `host_has_opid(q)`, as in unlink, rename and link. Devel's `host_prep_opid` proposed
    nothing without an op-id, so the PREPARE list is the same (cases T1 and T1-no-opid: 7 and 6).
- **`host_hashed_create_txn`:** the PREPARE loop is replaced by filling `cp` and calling
  `rc = host_create_txn_prepare(&cp);`. The `still_local` check, the drop and the mappings are unchanged.
- **Not touched (ruling A):** `host_expiry_collect`, the birth struct, `host_create_ex` (its reads and its recursion),
  and `host_expiry_enable_txn`.

## What a program sees

`open(O_CREAT|O_EXCL)`, `mknod()` and `symlink()` behave as before:
- the same errors, such as EEXIST for an existing name;
- the same mode, owner and times;
- the same expiry deadline for a birth under a folder policy.

The same PREPAREs go out in the same order. A call waits once per round of up to 32 PREPAREs, where it waited after
each. With up to 32 PREPAREs (all T cases and B1–B4, B7), that is one wait.

## Tests

### Count harness

`tests/test_txn_prepare_batch_create.py`, in `make test`, with a provisional 3 s budget row.
- It cuts `host_create_ex`, `host_expiry_collect`, `host_hashed_create_txn` and the new helpers, and compiles them
  against stubs.
- Per call, the stubs count the serial proposal waits, the batch waits and the proposals each covers, and the quorum
  reads per group.
- One program builds the source and its 14 mutants, and a child runs each variant.

| case | PREPAREs | waits, devel → fix | reads g0 + g2 (pinned, = devel) |
|---|---|---|---|
| T1 HASHED parent, new lane / T1-no-opid | 7 / 6 | 7 / 6 serial → 1 batch | 1 + 1 |
| T2 SPLITTING parent, old-key GUARD; also oversize and follower variants | 8 | 8 serial → 1 | 1 + 1 |
| T3 fence, T4 hold, T6 symlink | 8 | 8 serial → 1 | 1 + 1 |
| T5 pending (GUARD_VALUE) | 9 | 9 serial → 1 | 1 + 1 |
| B1 birth, root parent | 8 | 8 → 1 | 2 + 0 |
| B2 policy on the third folder, B4 two sources on one shard | 14 / 12 | → 1 | 1 + 3 |
| B3 policy on the parent, anchor on the dentry shard | 10 | → 1 | 0 + 2 |
| B5 20 folders deep; also oversize and follower variants | 50 | 50 serial → 2 | 11 + 12 |
| B5-no-opid: B5 without an op-id (seven steps on the parent's shard, so a source GUARD fills slot 32) | 49 | 49 serial → 2 | 11 + 12 |
| B6 60 folders deep | 130 | 130 serial → 5 | 31 + 32 |
| B7 a birth under a HASHED parent | 13 | → 1 | 2 + 2 |

What the harness checks in every case:
- **Order:** the stubs of `host_still_local` and DECIDE assert that every proposed PREPARE was covered by a wait. An
  oversize command goes alone and in order.
- **R2:** a folder's row is read only after its group's quorum read.
- **R1 is a pin (ruling B):** reads per group equal devel's, case by case. Its comment says that the collect piece is
  deferred: `test_k161_retained_create_parent` must keep failing with devel's lines only, and that test calls
  collect directly.
- **Refusal:**
  - A BUSY verdict, a failed proposal in a flush, and (for more than 32 PREPAREs) a first round refused all reach
    `host_drop_parts` with every part, never DECIDE, and wait no more after the refusal.
  - Mappings after a refused round (ruling D): `birth-stale-round1` (STALE → BUSY) for every birth;
    `birth-stale-round2` for B6 (round 1 accepted, round 2 refused; STALE → BUSY); `fence-stale-round1` for T3
    (STALE → AGAIN, then the retry as a birth commits once after one drop).
- **Encoding failure (review follow-up 1):** the third PREPARE fails to encode, before it is proposed; for more than
  32 PREPAREs the 34th fails as well, in round 2.
  - The handler returns INVAL and no wait runs on a reference the failed step never filled (`pack-no-wait` in the
    wait stub).
  - Every part is dropped and nothing is DECIDEd. In round 2, exactly one wait ran, for round 1.
- **Content:** each case's PREPARE list must equal `EXPECTED`. Each entry records the group, the kind, the op, the
  key class and shard, the version of a GUARD or EXCL, and the image length and value sum of an `EXCL_VALUE`. The
  table was made by this harness from devel `f27326313`'s serial source (`TRACE_ONLY=1`).

Mutants (ruling G). Each must fail its named check first, or (DIFFERS) pass every check and differ in its PREPARE
lists:

| mutant | killed by |
|---|---|
| `cohort-end-ignores-error` (the helper ends its cohort with `EFS_OK`) | `ASSERT pack-no-wait` |
| `no-room-before-policy` (the room check before a source's policy row is gone; it would write `refs[32]`) | `ASSERT guard-last-in-round` (B5-no-opid) |
| `no-batch-wait` | `ASSERT proposals && waited_upto==proposals` |
| `still-local-before-wait` | `ASSERT proposals && waited_upto==proposals` |
| `dseq-bump-serial` | `ASSERT seq==last_seq+1` |
| `no-drop-on-refusal` | `refused-dropped` |
| `drop-first-part-only` | `refused-all-parts` |
| `room-ignores-wait` | `round1-rc` |
| `opid-dropped` | `count` |
| `birth-stale-not-busy` | `stale-busy-rc` |
| `fence-stale-not-again` | `fence-again-retried` |
| `policy-expects-absent`, `source-guard-version-0`, `lane-stamp-on-parent-shard` | DIFFERS |

The planned `expiry-index-on-dsh` was dropped as equivalent: the index's anchor is in the dentry shard's group, and
the shard argument chooses only the group.

### Review follow-ups (`d7a081396`, tests only; the coordinator's review of piece 3)

1. **Encoding failure.** The link, rename and create harnesses fail the third PREPARE before it is proposed. The
   create harness also fails the 34th. The new mutant `cohort-end-ignores-error` is killed by `pack-no-wait` in all
   three. With that mutant, `host_command_cohort_end` would flush the steps already queued and drop the error. The
   helper would then wait on a reference never filled, and `link()` could return 0 with PREPAREs missing.
2. **Devel runs reach the P1 lines.** Without the helper, the link and rename tests now expect no mutants. The
   create test did so from the start. Red output from the final test versions:

| test | source fed (`EFS_RAFT_HOST_SOURCE`) | rc | lines |
|---|---|---|---|
| link | devel `f27326313` | 1 | 16 `P1 FAIL`, 0 R1, 0 ASSERT |
| create | devel `f27326313` | 1 | 38 `P1 FAIL`, 0 R1, 0 ASSERT |
| rename | `464ea0f7f` (devel just before piece 2's `0cb765be3`; `f27326313` already has piece 2 and passes) | 1 | 4 `P1 FAIL`, 1 `R1 FAIL` (B: g2 read twice), then `ASSERT k121-reread` (piece 2's read fix) |

The serial source passes the new encoding-failure case in all three: INVAL, one drop, no DECIDE.

### Review follow-up of piece 4 (tests only, after `6f0825c12`)

In B5 and B6 the parent's shard carries eight entries (its source pair and six handler steps), so every later
pair starts at an odd slot and round 1 always ends on a policy row. The room check before a policy row was
therefore never needed in any case: the mutant `no-room-before-policy`, which removes it, survived.

- **New case `B5-no-opid`:** without an op-id the parent's shard carries seven entries, so slot 32 is a source GUARD.
  - When the 33rd PREPARE (its policy row) is packed, round 1 must have been waited once with 32 proposals, and slot
    32 must be the GUARD (`guard-last-in-round`, in the pack stub).
  - After the call, there were exactly two waits and slot 33 is the policy row (`guard-last-policy-next`).
- **The mutant:** with the check gone, the GUARD's policy row would take `refs[32]`. The mutant is now killed by
  `guard-last-in-round`, before that write. Without the check, the child crashes with SIGSEGV instead.
- **Devel:** both checks are skipped on devel's serial source, which has no batch waits, so its red run stays P1-only
  (38 lines).
- **`EXPECTED`:** the case's 49-entry list comes from `f27326313` (`TRACE_ONLY=1`).

Mutants after this commit: link 10, rename 16, create 14. Eight copies at once on intel1, three rounds, per round:

| test | round 1 | round 2 | round 3 |
|---|---|---|---|
| create | 0.82 s | 0.81 s | 0.83 s |
| link | 0.38 s | 0.39 s | 0.39 s |
| rename | 1.08 s | 1.05 s | 1.05 s |

The load average was under 1. The runs are in `fu2-*.log` and `fu2-budget.txt` in the same directory.
`SHA256SUMS-p4fu2` has sha256 `a8f71e0fe86effcf1f460526028a84f7c808bf4a50c414e3cebab5cc3771074f`.

### Harnesses that cut create

All of these pass unchanged: `test_k189_still_local`, `test_symlink_create_gate`, `test_namespace_bounds`,
`test_namespace_envelope_fixture` and `test_retained_create_authority`.

`test_k161_retained_create_parent.py` is not edited (ruling E). It fails with devel's two lines only:
`host_append_transaction: 1 plain reads, table says 0; host_report_append_pack: 1 plain reads, table says 0`.

### On intel1 at `da8cd0697` (tests at `d7a081396`)

Raw output: `intel1:~/efs-artifacts/txnbatch-20261204/intel1-p4/`. `SHA256SUMS-p4` lists 40 files, including the gate
script `p4gate.sh`; its sha256 is `6014ddab2cce9d8bdda22ca4065fb677a8b77fe1c5fd88211177dfed2da79c41`.

- `make -j8 all`, `efsd`, `test-bins`: 0.
- `make -i test`: devel's eight failing commands only (`test_k161_retained_create_parent`, `test_append_cohort`,
  `test_forward_once`, `test_append_prepare_batch`, `test_publication_persistence`, `test_report_session_apply`,
  `test_k190_cut`, `test_append_extent`). `test_txn_stack_frames` passes with the new row.
- The create, link and rename tests, `test_txn_prepare_batch`, `test_txn_stack_frames`, `test_make_test_recipe` and
  `gen_settings.py --check`: all 0.
- Eight copies of the create test at once, three rounds: 0.77, 0.78 and 0.77 s per round (0.82, 0.81 and 0.83 s with
  B5-no-opid, as listed above). That is the 3 s row,
  provisional.
- Mounted tests (FUSE present), all 0:
  - `test_expiry_policy_live`, `test_k150_live_collect`, `test_w159_apply_wait`;
  - K189: `split_existing unlink:between rename:between link:prepared`, `name_matrix root nested --families-ab`,
    `mkdir_exclusive`;
  - `test_k192_mknod_burst`, `test_k193_kind_errnos`, `test_k206_namespace_live`;
  - K205: `forward_cut` and `prepare_stopped`;
  - `test_k209_late_prepare`, `test_k184_create_stale`, `test_concurrent_create_observer`, `test_smoke_symlink`.
- Sanitizers (`EFS_SAN_ONLY`, the same entries as pieces 1–3): tsan `k165_report_wait read_sites_mkdir` PASS; asan
  `k206_namespace_size retained_namespace_audit k165_report_wait` PASS.

## Stack frames (gcc 14.3.1 on intel1, `-fstack-usage`, bytes; ruling F)

| function | devel (`head2`) | fix `da8cd0697` | row |
|---|---|---|---|
| `host_hashed_create_txn` | 4,640 | 4,944 | (21,760, 23,552), unchanged |
| `host_create_ex` | 5,432 | 5,432 | (9,648, 11,264), unchanged |
| `host_create_txn_prepare` (new) | | 21,664 | (21,664, 23,552): new, provisional, gcc 14 on intel1 |
| `host_create_room` (`.constprop`) | | 48 | the file's default |
| `host_expiry_collect` | 1,440 | 1,440 | the file's default |

The caller grows by 304 bytes: `struct host_create_prep cp` lives on its frame while the helper runs. Neither row
rises.

## Timing (intel1, `scripts/evidence/txnbatch/create_batch.py`)

- **Setup:** three loopback members, TCP, node 1 leads both groups, one mount on node 1.
- **Calls:** N=50 per case, one at a time, each `open(O_CREAT|O_EXCL|O_WRONLY)` and `close`.
- **Rounds:** three, alternating devel (`head2`) and the fix (`p4`), right after the sanitizers, at load average 3–4.
- **Cases:**
  - H runs on a cluster with `EFS_FAULT_DIR_SPREAD_MIN=4`. Each file is the first use of an odd lane in a directory
    that has finished its split.
  - E1 and E20 run on a cluster with expiry on and one folder policy.

Medians in ms; the middle round's p10 to p90 is in parentheses.

| case | devel 1 / 2 / 3 | fix 1 / 2 / 3 |
|---|---|---|
| H: HASHED directory, first use of a lane in the other group (7 PREPAREs) | 25.1 / 25.6 (23.6–29.2) / 26.5 | 17.1 / 16.4 (14.6–19.1) / 16.3 |
| E1: a birth in the policy's folder (1 source; the driver's label says "one folder below") | 27.6 / 28.2 (25.3–31.1) / 27.9 | 12.8 / 12.8 (11.1–15.5) / 13.2 |
| E20: a birth 20 folders below the policy's folder (21 sources, 50 PREPAREs, 2 rounds) | 105.0 / 106.6 (101.0–111.8) / 105.6 | 35.3 / 36.0 (33.1–39.3) / 36.2 |
| mkdir (control, not changed) | 2.5 / 2.4 / 2.5 | 2.1 / 2.4 / 2.5 |

E20 still pays its 23 quorum reads (11 + 12), one per folder: that is the deferred collect piece.

- **Race**, every round on both trees: 40 names under the policy. Two mounts, on node 1 and node 2, create the same
  name with O_EXCL at once.
  - In each pair, one call returned 0 and the other -1 EEXIST, and the name is a regular file.
  - Afterwards every name was unlinked, created again and unlinked, with no failure and no name left. A PREPARE left
    behind would answer BUSY.
- **Driver fixes before the timed rounds,** both in the one trial file `try-create-p4.txt`, which keeps only the last
  trial:
  - The clusters' work directory was wrong.
  - The H case waited for `dir step` lines that efsd prints only when `EFS_FAULT_DIR_SERVE_FILE` is set. The driver
    now sets it to a file that is never made, as `test_k189_name_matrix`'s hashed shape does, so the migration is not
    held.

## Finding H: folder rows above the parent

No PREPARE guards `row.mode`, `row.nlink` or `row.generation` of a folder above the parent, in devel or with the fix;
this piece does not change that.

In POSIX terms, nothing was found (by reading the code; not tested):
- Such a folder has a descendant, so `rmdir(2)` on it fails with ENOTEMPTY, and its inode number cannot be freed and
  reused with a new generation.
- `chmod(2)` cannot change `S_IFMT`.
- `rename(2)` of any folder in the chain rewrites that folder's `pver`, which each source GUARDs. The GUARD
  refuses that create's PREPARE: STALE maps to BUSY, and every part is dropped.

So a create cannot inherit a deadline from a folder that is no longer above it.

## Not verified

- The harness stubs `host_wait_refs`, the forward to a leader and the KV. A round where one group answers OK and the
  other BUSY, or times out, is covered only by the mounted tests.
- No case forces a leader change inside a create's rounds. `test_k205_prepare_stopped` and `forward_cut` pass.
- Timing ran on intel1 only: leaders on one member, no forwarding, and no depth over 20 (B6's 130 PREPAREs is a
  harness case only).
- The new test and driver ran on Python 3.12 (intel1) and on the Mac, not on 3.9. They use no f-strings, `match` or
  3.10+ syntax.
- The collect reads, one per folder, are deferred (ruling A). They are pinned, not reduced.
- Finding H comes from reading the code; no case changes a folder above the parent during a create.

## Reproduce

```bash
python3 tests/test_txn_prepare_batch_create.py
python3 scripts/evidence/txnbatch/create_batch.py <built tree>   # make all efsd test-bins tests/faults/efsd there; N=50, RACE=40
```

- **Red run:** `git show f27326313:src/server/raft_host.c > f.c`, then
  `EFS_RAFT_HOST_SOURCE=f.c python3 tests/test_txn_prepare_batch_create.py`. The same works for the link test.
- **Rename red run:** use `464ea0f7f` in place of `f27326313`.
- **Regenerate `EXPECTED`:** add `TRACE_ONLY=1` to the red run, and copy the `TRACE 0` lines.
