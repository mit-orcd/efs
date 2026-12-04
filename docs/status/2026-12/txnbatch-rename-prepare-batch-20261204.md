# txnbatch piece 2: rename proposes its PREPAREs in batches (Dec 4)

This is piece 2 of 4 of the coordinator's serial-wait review (`server_raft_host_rename_at`). It is performance work,
not an alpha gate.

**Verdict: PASS.**

- **Count:** 0 serial PREPARE waits, from 6, 8, 9, 13 and 54 in cases A, B, D, E and G. At most ceil(PREPAREs / 32)
  batch waits: 1 in A to E, 2 in G. One quorum read per raft group in each attempt, from 2 or 3 reads of group 2.
- **Behaviour:** the mounted tests on intel1 pass.
- **Timing:** `rename(2)` medians on intel1 fall to about half in every case.
- **Stack frames:** the handler's frame shrinks; the new helper has a provisional row.

The ancestor walk's reads (`host_pver_guard_chain`) are unchanged by the coordinator's ruling, and stay for a later
piece.

**Tested source:** branch `claude/txn-prepare-batch-680920`, on devel `59e85ef68` (piece 1 merged into the branch).
- The full gate ran at `77ea92341`.
- At `b4d1f429d` the build, the rename count test, `test_txn_stack_frames`, `test_make_test_recipe`, the three edited
  K harnesses, timing rounds 4 and 5 and the race were rerun. `src/` is identical to `77ea92341`.
- devel `f6dff3c19` (wave 261, piece 1 landed) is merged at the head. It changes no line under `src/`: only the
  piece 1 frame and budget rows, devel's side kept. `test_txn_stack_frames` passes with the merged table on intel1.

**Baseline:** devel `59e85ef68`. Devel's `3e1983493` and `f6dff3c19` change no line of `raft_host.c`; the intel1
baseline recorded for piece 1 at `59e85ef68` stands.

**Host:** intel1 (8 cores, gcc 14.3.1, Python 3.12, TCP, buffered I/O, nothing else running). amd has been unreachable
since about 03:15 on Dec 4.

## What changed (`src/server/raft_host.c`)

- **New functions:**
  - `struct host_rename_prep`: the caller's locals, pointers for keys and values, scalars by value.
  - `struct host_rename_round`: the command cohort and 32 references.
  - `static int host_rename_room(...)`: flushes and waits a full round before the next PREPARE.
  - `static __attribute__((noinline)) int host_rename_txn_prepare(const struct host_rename_prep *)`.
- **What the helper proposes:** every PREPARE the handler proposed one at a time, in the same order:
  - the per-part loop;
  - the aliased reap marker;
  - the ancestor pver GUARDs;
  - the victim's lane-dseq GUARDs.

  Each PREPARE goes into a `host_command_cohort` with a reference, and the helper waits with `host_wait_refs` once per
  round of `HOST_RENAME_REFS` (32) references. The array is fixed on the helper's stack (coordinator's ruling). A
  directory rename's guards can exceed 32 and then wait in rounds, never per PREPARE. A refused round stops the phase,
  and the later PREPAREs are not proposed.

  The five blocking `host_prep` EXCL/GUARD calls (directory pver PUT, victim row DEL, victim dseq GUARD, reap marker,
  guards) became `host_prep_async` with a reference. The op-id step is proposed only with an op-id (`host_has_opid`),
  so no reference stays empty.
- **What stays in `server_raft_host_rename_at`, in its place:**
  - every read, capture and check (K126 `host_victim_check`, K149, K221);
  - the txid;
  - K165 pin step A (`host_ug_pin_victim`) and step B (`host_ug_pin`), each with its own wait;
  - `host_victim_lease_moved` and the pin's drop on refusal, all before the helper;
  - after the helper: `host_still_local` (both parents), the drop (`host_drop_parts` on every part) or DECIDE
    (`host_txn_commit` / `host_txn_commit_ex` with the K121 guard pack), `host_aborted_busy`, and `rename_done`.
- **Reads:** a covered mask local to the attempt (`covered`). The reads of the source dentry's, destination dentry's
  and moved inode's groups test the mask. Before, they compared with the parent's group only, so the destination
  parent's group was read again when the inode or a dentry lane was in it.
  - `rcov` (for `host_ug_capture_own`, `host_victim_check`) is this mask.
  - The HASHED victim directory's lane read uses `host_read_inode_lanes_reuse` with a copy of it.
  - Every read precedes pin A, the first proposal. Nothing is carried across a proposal or a retry (K121).
- **Unchanged:**
  - `host_pver_guard_chain` (its signature and its reads; the ruling), `host_wait_refs` and the cohort.
  - Limits: `HOST_CMD_COHORT_MAX`, `EFS_TXN_MAX_PART`, `EFS_TXN_NAMESPACE_MAX_PART`.
  - The `host_read_inode_lanes` after the commit, for the reply.

## What a program sees

`rename(2)` and `renameat(2)` return the same values and errors as before, with the same effect on the namespace.

Before, the handler proposed each PREPARE alone and waited until it was committed and applied (a log append and fsync
on a quorum) before the next. Now it proposes them together and waits once, or once per 32. When this member leads
the groups, they share one log sync.

Measured on intel1: three loopback members, one mount on node 1, node 1 leading both groups, TCP. The faults efsd
(`scripts/evidence/txnbatch/rename_batch.py`, N=50 per case, three rounds alternating devel and fix). The source
directory is in group 0 and the destination in group 2; both are made at the mount's root, because only the root's
children spread over both groups.

| `rename(2)` median (p10, p90), us | devel `59e85ef68`, rounds 1 / 2 / 3 | fix `77ea92341`, rounds 1 / 2 / 3 |
|---|---|---|
| A: file, same directory | 15,002; 15,160; 14,366 | 7,573; 12,559 (p10 7,133, p90 21,104); 7,903 |
| B: file, across directories (two groups) | 19,348; 19,921; 19,315 | 10,548; 10,088; 9,908 |
| D: B over an existing one-link file | 23,183; 22,938; 23,347 | 13,604; 14,263; 13,973 |
| E: directory into a directory three levels down | 31,847; 31,719; 31,621 | 16,633; 17,351; 16,952 |
| `mkdir(2)` on the same cluster | 2,448; 2,487; 2,406 | 2,455; 2,415; 2,379 |

Rounds 4 and 5, fix at `b4d1f429d` (same `src/`):

| `rename(2)` median, us | devel, rounds 4 / 5 | fix, rounds 4 / 5 |
|---|---|---|
| A | 14,417; 14,972 | 8,090; 12,811 (p10 7,090, p90 20,611) |
| B | 19,308; 19,679 | 10,139; 10,261 |
| D | 23,564; 23,619 | 14,008; 13,798 |
| E | 30,965; 32,014 | 16,927; 16,620 |
| `mkdir(2)` | 2,487; 2,461 | 2,473; 2,435 |

Load average at the start of the runs was 0.4 to 3.6.

**Finding, cause not identified:** case A on the fix is bimodal. Rounds 2 and 5 have medians of 12.6 and 12.8 ms
with a p90 near 21 ms; rounds 1, 3 and 4 have medians of 7.6 to 8.1 ms. Devel's case A never does this (14.4 to
15.2 ms, p90 at most 18.1 ms), and cases B, D and E on the fix are steady. Even the slow rounds stay under devel's
median. Case A is the only one whose PREPAREs are almost all on one shard (the directory's), in one flush.

**Case A with the batch-observation counters (piece 2b, intel1, fix `b4d1f429d` build plus the piece 2b test and
driver; no `src/` change).** The candidate cause was `efs_raft_disk_sync_release` skipping the fsync while another
caller's hold is open, so the batch waits for that caller's release. The counters are readable without a `src/`
change: `EFS_BATCH_OBS=1` makes each member print a cumulative `batch-obs {...}` line about every 5 s.
`scripts/evidence/txnbatch/rename_hold_obs.py` renames one file back and forth in one directory for 60 s (about 5,500
calls) and, per window between two dumps, prints the renames' median and p90 next to the counter deltas. Three runs,
load average 1.3 to 4.0, about 4 minutes of host time.

| run | first window | last window | windows over 10 ms |
|---|---|---|---|
| 1 | 8.0 ms (p90 9.9) | 14.7 ms (p90 20.4) | 5 of 8 |
| 2 | 8.0 ms (p90 9.9) | 14.5 ms (p90 19.9) | 9 of 11 |
| 3 | 7.9 ms (p90 9.8) | 14.5 ms (p90 19.9) | 6 of 9 |

In every window, fast or slow:
- `hold_skip` 0, and `hold_open` = `hold_close`;
- `hold_us`: mean 28 to 32 us, max 0.4 to 1.7 ms;
- `hold_depth`: mean 1.6, max 2 or 3;
- about 4.0 fsyncs per rename (`sync` / renames), `sync_us` mean 1.1 to 1.3 ms;
- `sync_wait_us` in 8 to 43 waits per window (of 1,300 to 4,000 fsyncs).

**What it shows:** the hold candidate does not explain the slow rounds. Holds last about 30 us, no fsync is skipped
for a hold, and fsyncs per rename and their time do not change between fast and slow windows. Case A is not two
modes in these runs: its median climbs steadily with the renames done, from 8 to 14.5 ms within a minute, the same
way in each run. Node 1's `kv-obs` lines show the memtable growing from 0 to about 3.3 MB over each run with no flush
(`l0=0`). That matches the climb in time; it is a correlation, not a cause. The earlier timing rounds ran case A
after other cases on a fresh cluster, so where a round starts on this curve may set its median. Not investigated
further (bounded by the coordinator to 20 minutes). Raw output: `intel1:~/efs-artifacts/txnbatch-20261204/intel1-p2b/`
(`SHA256SUMS-p2b`, 44 files, sha256 `169ea23af21f6890ba3391fc60a3999d65b5d921433b441464b4bcd55451b04d`; the first
three runs, `obs-noparse-*`, found no dump because the parser missed the log's timestamp prefix).

**Case A drift, devel against the fix (coordinator's question, intel1).** The same driver, 60 s each, run once on
a devel `f6dff3c19` tree (built for this run) and then on the fix tree. Load average 1.6 at the start, 4.2 at the end.
Per window: the renames' median and p90 (ms), the renames done by the window's end, and node 1's memtable size from
its last `kv-obs` line.

| window | devel median / p90 | devel done | devel memtable | fix median / p90 | fix done | fix memtable |
|---|---|---|---|---|---|---|
| 1 | 15.1 / 17.4 | 481 | 0.30 MB | 8.0 / 10.0 | 259 | 0.16 MB |
| 2 | 15.9 / 18.1 | 1,103 | 0.67 MB | 8.3 / 10.3 | 1,440 | 0.53 MB |
| 3 | 16.7 / 18.8 | 1,404 | 0.85 MB | 9.8 / 12.2 | 2,447 | 1.48 MB |
| 4 | 17.0 / 19.3 | 1,696 | 1.03 MB | 11.0 / 13.8 | 2,902 | 1.75 MB |
| 5 | 17.4 / 19.7 | 1,983 | 1.20 MB | 11.6 / 15.0 | 3,748 | 2.26 MB |
| 6 | 18.2 / 21.1 | 2,531 | 1.37 MB | 13.3 / 17.2 | 4,486 | 2.70 MB |
| 7 | 18.6 / 22.1 | 2,797 | 1.69 MB | 14.0 / 18.3 | 4,841 | 2.91 MB |
| 8 | 19.3 / 22.8 | 3,056 | 1.84 MB | 14.2 / 19.4 | 5,177 | 3.11 MB |
| 9 | 19.2 / 22.6 | 3,314 | 2.00 MB | 15.3 / 19.6 | 5,500 | 3.31 MB |
| 10 | 20.1 / 23.8 | 3,802 | 2.29 MB | | | |

**Answer: devel drifts the same way.** Its median rises from 15.1 to 20.1 ms over 3,800 renames. That is about 2.5 ms
per MB of memtable; the fix's 8.0 to 15.3 ms over 5,500 renames is about 2.3 ms per MB. The drift belongs to devel (a
growing memtable while one name is renamed back and forth), not to this piece; the fix stays about 5 to 7 ms under
devel all along. The cause inside the KV is not investigated. Raw output: `intel1:~/efs-artifacts/txnbatch-20261204/intel1-p2c/`
(`SHA256SUMS-p2c`, 9 files, sha256 `73a9b29a87bff3c6c70b48e6a03b69cf25e2d3648377de228f2b0ddcf0cec487`). The devel
tree and the run trees were removed afterwards.

**Refusal race** (same driver, rounds 4 and 5, both trees): 40 names. A mount on node 1 and a mount on node 2 rename
the same file at once to two different names in the other directory.
- Every time, one call returned 0 and the other ENOENT; the winner's name held the inode and the loser's name did not
  exist.
- Afterwards every name was used again, and every call returned 0: the winner renamed back, the loser's name created
  and unlinked, the source unlinked.
- No name was left, so no PREPARE of a losing transaction stayed in the way.

The handler logs no line for a refused rename, so refusals were not counted.

Each run checks the result, and every run passed:
- the old name is gone;
- the new name has the moved inode;
- a replaced target's inode is gone.

Fix round 2's case A has a wide spread (p90 21 ms), not seen in the other rounds; nothing else ran on the host.

Fix `77ea92341` and head `3f8165060` differ only in the test-table rows.

## Tests

### Count harness

`tests/test_txn_prepare_batch_rename.py` (in `make test`, budget row 5 s from wave 262; piece 2c: slowest copy 1.03 s, see below; first version 1.88 / 1.85 / 1.85 s for three
rounds of eight copies on intel1) cuts `server_raft_host_rename_at` from the source with its PREPARE helpers, the
helper and the command cohort. It compiles them against stubs that count, per call:
- serial proposal waits;
- batch waits and the proposals each covers (the references of a round are exactly the entries proposed since the
  last wait);
- quorum reads per group;
- the ancestor walk's reads, counted apart (`host_pver_guard_chain` is stubbed);
- the K165 pin's two waits.

Cases. The old parent is in group 0; the new parent, the inode and the victim are in group 2. The op-id is present.

| case | before (red at `464ea0f7f`) | after |
|---|---|---|
| A: same LOCAL directory, file | 6 serial, 0 batch, reads g0 1 g2 1 | 0 serial, 1 batch, 1 and 1 |
| B: across LOCAL directories, file | 8 serial, reads g2 2 | 0, 1, 1 and 1 |
| D: B over a one-link file (pin A, pin B, reap marker); also oversize and follower-group variants | 9 serial + 2 pin waits, reads g2 2 | 0, 1, + 2 pin waits, 1 and 1 |
| E: directory across directories, three hops deep (4 ancestor guards) | 13 serial, reads g2 2, ancestor walk 4 | 0, 1, 1 and 1, ancestor walk 4 |
| F: E over an empty LOCAL directory (victim row EXCL DEL, victim dseq GUARD) | (added after the red commit) | 15 PREPAREs: 0, 1, 1 and 1 |
| G: E over an empty HASHED directory with 40 used lanes (54 PREPAREs) | 54 serial, reads g2 3 | 0, 2 (rounds of 32), 1 and 1 |

D also runs with the victim on shard 2. Its reap marker's anchor then aliases the victim's shard, so the marker is
proposed after the loop.

What the harness checks in every case:
- **Order:** the stubs of `host_still_local` and DECIDE assert that every proposed PREPARE was covered by a wait. The
  pin stubs assert that nothing was proposed before pin A. The lease-check stub asserts that pins A and B came first.
  The first proposal asserts that the lease check ran.
- **Refusal:** a BUSY verdict and a failed proposal in a cohort flush each reach `host_drop_parts` with all parts, and
  never DECIDE. In G (two rounds) a second run refuses only the first round's wait (piece 2b, reviewer N1): the
  helper returns BUSY after one wait, every part is dropped, and DECIDE is not reached.
- **Content** (piece 2b, reviewer N2): the pack stubs write the PREPARE's kind, op and the key's first two bytes (key
  class and shard) into the command; the propose stubs record `group:kind:op:key class:key shard` per PREPARE in
  proposal order. Each case's list must equal the table `EXPECTED` in the test, and the PREPARE count is exact
  (A 6, B 8, D 9, E 13, F 15, G 54).
  - How the table was made: once, by this harness on devel `f6dff3c19`'s serial source, before the helper existed
    (`git show f6dff3c19:src/server/raft_host.c > f.c`, then the harness with `EFS_RAFT_HOST_SOURCE=f.c` and
    `TRACE_ONLY=1`, which runs only the success paths and prints a `TRACE` line per case). The fix's lists are
    identical to devel's in every case: the batch changes when the PREPAREs are waited for, not which are proposed or
    in what order.
  - Piece 2c (second review): a GUARD or an EXCL also records its expected version (low 16 bits, `:v<n>`). The
    version stubs answer a value derived from the key, so another key's version shows. New case H: a file renamed
    across two HASHED directories, so both lane stamps run (`stamp_src`, `stamp_dst`); the lane-shard stub depends
    on the directory's inode (10 PREPAREs). `EXPECTED` was regenerated the same way on `f6dff3c19`'s serial source
    (devel `c6440f028`, with the helper, gives the same lists).
  - The comparison is strict about order across groups too, although only the order within one group matters for
    correctness.
- **K121:** the attempt after a refused one reads both groups again.

Mutants killed:
1. the destination PUT proposed alone (`NULL` reference);
2. the batch wait removed;
3. the inode's group read again;
4. the victim pin after the batch;
5. the lease check before the pin;
6. `host_still_local` before the helper;
7. the drop limited to the first part;
8. no drop on refusal.

Added in piece 2b (`b95050fbb`):

9. `room-ignores-wait`: `rc = EFS_OK;` after the wait in `host_rename_room`; killed by G with only the first round
   refused;
10. `two-dseq-bump-dropped`: the destination directory's dseq bump removed (count);
11. `opid-dropped`: the op-id PREPARE on the destination shard removed (count);
12. `dseq-key-for-ddseq`: `k_dseq` passed where `k_ddseq` belongs (killed by the content list: the key's shard is the
    old parent's);
13. `guard-as-excl`: the ancestor GUARD proposed as EXCL (killed by the content list).

Added in piece 2c:

14. `ndseq-guard-ever`: the victim directory's dseq GUARD with `c->ever` where `c->gver2` belongs (content list,
    case F). In POSIX terms: `rename()` over a directory that has just become non-empty must fail with ENOTEMPTY or
    EEXIST and never return 0; a GUARD on the wrong version would not see the new entry.
15. `dst-stamp-uses-prow`: always `c->prow` in place of `c->same ? c->prow : c->dprow` (content list, case H): the
    old directory's lane row would get the new directory's mtime/ctime stamp.

**Which check kills each mutant (third review).** A non-zero exit no longer counts as a kill by itself: a mutant
that crashed in a stub for another reason would have passed. Every check in the harness prints its text before the
child exits (`ASSERT <expression>`; the checks in `main` carry a tag, for example `refused-all-parts` or `round1-rc`).
The test holds, per mutant, the check that must fire first (`KILLED_BY`): for example `drop-first-part-only` must
fail `refused-all-parts`, `room-ignores-wait` must fail `round1-rc`, and `inode-group-read-again` the R1 line. The
four content mutants must pass every check and differ only in their PREPARE lists. The four ancestor guards now
carry four versions (`0x70b` to `0x70e`); the table was regenerated on `f6dff3c19` the same way.

**Run time (piece 2c).** The test now builds one program for all 16 variants (the source and 15 mutants): each
variant's `host_rename_room`, `host_rename_txn_prepare` and handler are renamed by macro, and `main` forks one child per
variant. A failed assert ends a child through a SIGABRT handler with exit status 134 and no core dump; dumping a core
had cost about 60 ms per mutant on intel1. On intel1, eight copies at once, three rounds: slowest copy 1.03, 0.99 and
1.02 s (2b: 3.1 to 3.3 s). Solo on the Mac: 0.47 s. One gate command, as before; the 5 s row is unchanged.

### Harnesses that cut rename

These source-text harnesses were updated for the helper (the checks are unchanged):
- `test_k121_recapture.py` reads the helper's body in place of its call;
- `test_k165_pin_source.py`: the first PREPARE is the helper call;
- `test_k166_rename_dseq.py` ignores the helper's designated initialiser.

`test_k161_retained_create_parent.py` is not touched. It reports devel's two lines only (`host_append_transaction`,
`host_report_append_pack`).

### On intel1 at `77ea92341`

Raw output: `intel1:~/efs-artifacts/txnbatch-20261204/intel1-p2/` (SHA256SUMS over `intel1/` and `intel1-p2/`, sha256
`215d294940461435886a764991bd3699693c526ac11bfc560ca513fc9a156886`, 110 files).

- `make -j8 all`, `make -j8 efsd`, `make test-bins`: 0.
- `make -i test`:
  - devel's own eight failing commands (`test_k190_cut`, `test_append_extent`, `test_report_session_apply`,
    `test_k161_retained_create_parent`, `test_append_cohort`, `test_forward_once`, `test_append_prepare_batch`,
    `test_publication_persistence`);
  - and `test_txn_stack_frames` until the new helper's row: `host_rename_txn_prepare` 21,632 over the 8,192 default.
    It is 0 with the row at `3f8165060`.
- `test_txn_prepare_batch_rename`, `test_txn_prepare_batch`, `test_make_test_recipe`, `gen_settings.py --check`: 0.
- Harnesses that cut a touched function, all 0 except `test_k161` (devel's): `test_k121_recapture`,
  `test_k126_rename_split_absent`, `test_k149_rename_victim_order`, `test_k165_pin_source`, `test_k166_rename_dseq`,
  `test_k167_victim_lease_recheck`, `test_k189_still_local`, `test_lookup_read_group`, `test_lookup_path_authority`,
  `test_namespace_leader_route`, `test_readdir_source_cursor`, `test_readindex_operation`, `test_truncate_read_reuse`,
  `test_prepare_cohort`, `test_k165_drop_faults`.
- Mounted (FUSE present, no NOTRUN in the logs), all 0:
  - K121: `dirop`, `dup_entry`, `decision_rows`, `client_refresh`, `late_entry`, `fwd`, `unlink_link`, `pin_recovery`.
  - K126: `victim`, `rename_guard`, `client_refresh rename`.
  - `test_k149_rename_stale_victim`, `test_k165_rename_stale_pause`.
  - K189: `commit_aborted unlink`, `mkdir_exclusive`, `split_existing unlink:between rename:between link:prepared`,
    `name_matrix root nested --families-ab`.
  - K205: `forward_cut`, `prepare_stopped`.
  - `test_k209_late_prepare`, `test_k221_rename_unlinked_dest`.
- Sanitizers (`EFS_SAN_ONLY`), the same entries as piece 1; no entry runs rename: tsan `k165_report_wait
  read_sites_mkdir` PASS; asan `k206_namespace_size retained_namespace_audit k165_report_wait` PASS.

## Stack frames (gcc 14.3.1 on intel1, `-fstack-usage`, bytes)

| function | devel `59e85ef68` | fix `77ea92341` | row |
|---|---|---|---|
| `server_raft_host_rename_at` | 10,392 | 10,344 | 13,312, unchanged |
| `host_rename_txn_prepare` (new) | | 21,632 | 23,552 new, provisional, gcc 14 on intel1 |
| `host_rename_room` (new) | | 48 | file default |
| `host_prep_async` | 9,232 (`.constprop`) | 9,232 | unchanged |
| `server_raft_host_mkdir` / `rmdir` / `link` | 23,816 / 80,736 / 3,072 | 23,848 / 80,768 / 3,088 | unchanged |

`test_txn_stack_frames.py` passes on intel1 with the new row. The coordinator measures gcc 11.

## Not verified

- The harness stubs `host_wait_refs`, the forward to a leader, the K165 pins and the ancestor walk. A batch where one
  group answers OK and the other BUSY, or times out, is covered only by the mounted tests (`test_k165_rename_stale_pause`,
  `test_k126_rename_guard`, `test_k221_rename_unlinked_dest`).
- No case forces a leader change inside the rename's batch (K205: `test_k205_prepare_stopped` and `forward_cut` pass).
- The ancestor walk still reads each hop's group (case E: 4 reads for a destination three hops deep). That is a later
  piece, once `test_k161_retained_create_parent.py` is green on devel.
- Paths the harness does not reach: HASHED parents (lane stamps, tombstones), a SPLITTING destination (the local DEL,
  K189's old-key guard), expiry, and a victim with a lease (`xput`). The mounted K189 split and name-matrix tests
  reach the SPLITTING and old-key paths on real members.
- Not timed: leaders on different members, a forwarding handler, HASHED directories, and a target with a lease.
  Timing is on intel1 only.
- The new test and drivers ran on Python 3.12 (intel1) and the Mac, not on 3.9 (intel1 has no 3.9). They use no
  f-strings, `match` or 3.10+ syntax.
- Piece 2c on intel1: rc 0, 15 mutants killed (11 by exit status 134, 4 by the content list); raw output
  `intel1:~/efs-artifacts/txnbatch-20261204/intel1-p2c-test/` (`SHA256SUMS-p2c-test`, 28 files, sha256
  `87ef930628429fb2f9b20e0ab39f4a6f4496152cb7522b78c307536bdf7354e1`).
- Piece 2b, the count test on intel1: rc 0; eight copies at once, three rounds, 3.12 to 3.28 s each (the 5 s row of
  wave 262 is unchanged).

## Reproduce

```bash
python3 tests/test_txn_prepare_batch_rename.py
python3 scripts/evidence/txnbatch/rename_batch.py <built tree>   # make all efsd test-bins in that tree; N=50
SECS=60 python3 scripts/evidence/txnbatch/rename_hold_obs.py <built tree>   # case A with EFS_BATCH_OBS=1 (piece 2b)
```
