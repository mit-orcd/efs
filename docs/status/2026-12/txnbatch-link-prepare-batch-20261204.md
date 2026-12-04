# txnbatch piece 3: link proposes its PREPAREs as one batch (Dec 4)

This is piece 3 of 4 of the coordinator's serial-wait review (`server_raft_host_link`). It is performance work, not
an alpha gate.

**Verdict: PASS.**

- **Count:** 0 serial PREPARE waits, from 5 to 8. One batch wait per call. One quorum read per raft group, as
  before.
- **Behaviour:** the mounted tests on intel1 pass, and so does the new race driver.
- **Timing:** `link(2)` medians on intel1 fall from 14.7 to 7.3 ms with one group and from 16.0 to 10.1 ms with
  two groups (three alternating rounds; mkdir, the control, unchanged). The race of two mounts passes in every round.
- **Stack frames:** the new helper has a provisional row. The handler's frame grows by 168 bytes, the helper's
  argument struct, and its row is unchanged.

**Tested source:** branch `claude/txn-prepare-batch-680920`, `src/` at `7ee61c7c8`.
- devel `f27326313` is merged (`c845635db`).
- The commit after `7ee61c7c8` changes no line under `src/`: the frame row, the budget note and this page.

**Baseline:** the intel1 tree `head2`, whose `src/` is devel `c6440f028`'s. Devel's `f27326313` changes no line under
`src/server/raft_host.c` from `c6440f028`.

**Host:** intel1 (8 cores, gcc 14.3.1, Python 3.12, TCP, buffered I/O, nothing else running). amd has been unreachable
since about 03:15 on Dec 4.

## What changed (`src/server/raft_host.c`)

- **New:** `struct host_link_prep` (the caller's locals by pointer: keys, lengths, deltas, the dentry value and its
  before image, the expiry key, value and length, the old-key guard and its version, the flags, `q`, `now`, the
  shards) and `#define HOST_LINK_REFS 8`.
- **New:** `__attribute__((noinline)) static int host_link_txn_prepare(const struct host_link_prep *)`.
  - It owns one `host_command_cohort` and eight references on its own stack, so the cohort is off the handler's
    frame while DECIDE runs.
  - It runs the same loop over the transaction's parts, with the same steps in the same order. Each step gets a
    reference, then come `host_command_cohort_end` and one `host_wait_refs`.
  - The comment lists the eight steps:
    - dentry `EXCL_VALUE`, dseq bump, lane stamp and op-id on the dentry shard;
    - the parent delta and the K189 old-key GUARD on the parent's home shard;
    - the expiry record and the inode delta on the inode's shard.
  - **Reference bound (coordinator's ruling 1):** before each shard's steps, an explicit check for room (4 on the
    dentry shard, 2 on the others) fails with INVAL before a ninth proposal. That is the path a failed proposal
    takes: the helper returns the error, and the caller drops every part by txid and never DECIDEs. There is no
    `_Static_assert`.
  - **Op-id step (ruling 2):** guarded by `host_has_opid(q)`, as in unlink and rename. Devel's `host_prep_opid`
    proposed nothing for a request without an op-id, so the PREPARE list is the same with and without the guard. The
    test has both cases (A with an op-id, A-no-opid without: 6 and 5 PREPAREs).
- **`server_raft_host_link`:** the PREPARE loop is replaced by `rc = host_link_txn_prepare(&lp);`.
- **Unchanged (ruling 3):**
  - the reads, including the post-commit `host_read_inode_lanes`;
  - `host_old_key_capture`, forwarding, op-id admission and replay;
  - `host_txn_commit`, `host_drop_parts`, `host_still_local`, `host_wait_refs` and the cohort.

## What a program sees

`link(old, new)` gives the same results as before: the same errors (EEXIST for an existing name, EINVAL for a
directory or an inode with an expiry deadline), the same `st_nlink` and times. The same PREPAREs are proposed in the
same order. A call waits once for all of them, where it waited after each.

- With the parent and the inode in one group, every PREPARE goes into one cohort and one flush.
- With two groups, the PREPAREs of each group are flushed in order within their group.
- Every PREPARE is covered by the one wait before `host_still_local` and before DECIDE.
- A refusal (BUSY) or a failed proposal in a flush drops every part, and DECIDE is not reached.

## Tests

### Count harness

`tests/test_txn_prepare_batch_link.py` (in `make test`, budget row 3 s, provisional). It cuts `server_raft_host_link`
with its PREPARE helpers, the new helper and the command cohort, and compiles them against stubs that count, per call:
serial proposal waits, batch waits and the proposals each covers, and quorum reads per group before the first
proposal. The post-commit `host_read_inode_lanes` is asserted to run after DECIDE and is not counted. One program builds
the source and the nine mutants, and a child per variant runs, as in piece 2c.

Cases. The linked inode is on shard 6 (group 2). Each has an op-id unless noted.

| case | PREPAREs | before (red at `adade4614`) | after |
|---|---|---|---|
| A: LOCAL parent, one group | 6 | 6 serial, 0 batch | 0 serial, 1 batch |
| A-no-opid: A without an op-id | 5 | 5 serial | 0, 1 |
| B: LOCAL parent, two groups | 6 | 6 serial | 0, 1 |
| B-expiry-present: B with an expiry record (its PUT, not its DEL) | 6 | 6 serial | 0, 1 |
| C: HASHED parent, the name's lane not yet used | 7 | 7 serial | 0, 1 |
| D: SPLITTING parent, the K189 old-key GUARD (a full cohort of eight); also oversize and follower-group variants | 8 | 8 serial | 0, 1 |

Reads were one per group in every case before, and they stay so.

What the harness checks in every case:
- **Order:** the stubs of `host_still_local` and DECIDE assert that every proposed PREPARE was covered by a wait. The
  oversize command goes out alone, in order.
- **Refusal:** a BUSY verdict, and a failed proposal in a cohort flush, each reach `host_drop_parts` with every part
  and never reach DECIDE.
- **Content:** each case's PREPARE list must equal `EXPECTED` in the test, with an exact count. A PREPARE is
  recorded as group, kind, op, key class, key shard and, for a GUARD or an EXCL, the expected version.
  - For an `EXCL_VALUE` the record also holds the length of its expected image (0 = absent) and a 16-bit sum of the
    new value (ruling 4).
  - The table was made once by this harness, on devel `c6440f028`'s serial source (`TRACE_ONLY=1`,
    `EFS_RAFT_HOST_SOURCE`). The fix's lists are identical.
  - The comparison is strict about order across groups too, although only the order within one group matters for
    correctness.

Mutants. Each must fail its named check first, or (DIFFERS) pass every check and differ in its PREPARE lists:

| mutant | killed by |
|---|---|
| `no-batch-wait` | `ASSERT proposals && waited_upto==proposals` (the `host_still_local` stub) |
| `dseq-bump-serial` (the dseq bump with a NULL reference) | `ASSERT seq==last_seq+1`: it went out ahead of the dentry still held in the cohort |
| `still-local-before-wait` | `ASSERT proposals && waited_upto==proposals` |
| `no-drop-on-refusal` | `refused-dropped` |
| `drop-first-part-only` | `refused-all-parts` |
| `opid-dropped` | `count` |
| `old-key-guard-version-0` | DIFFERS (case D) |
| `lane-stamp-on-parent-shard` | DIFFERS (cases C and D) |
| `dentry-expects-new-value` | DIFFERS |

`dentry-expects-new-value` sends the dentry's `EXCL_VALUE` with the new value as its expected image (ruling 4). In
POSIX terms, `link()` onto an existing name must fail with EEXIST and never return 0. A PREPARE that expects the new
dentry would accept a name that already holds it.

### The rename harness (`f925d9784`, the third review)

`tests/test_txn_prepare_batch_rename.py` gets the same `KILLED_BY` structure:
- every check prints its text before the child exits;
- each of its 15 mutants must fail its expected check, or pass every check and differ in its PREPARE lists;
- the four ancestor guards carry four versions.

The table was regenerated on `f6dff3c19`'s serial source. Its row (5 s) is the coordinator's.

### Harnesses that cut link

`test_k121_recapture`, `test_k189_still_local`, `test_namespace_leader_route`, `test_lookup_read_group`,
`test_readindex_operation` and `test_prepare_cohort` pass unchanged. `test_k161_retained_create_parent.py` is not
touched; it reports devel's two lines only (`host_append_transaction`, `host_report_append_pack`).

### On intel1 at `7ee61c7c8`

Raw output: `intel1:~/efs-artifacts/txnbatch-20261204/intel1-p3/` `SHA256SUMS-p3`, 45 files, sha256
`bc80b41bd1c238fbc93598d3b6c94596342fd87fb2ccc36636b520e107786d7b`.

- `make -j8 all`, `make -j8 efsd`, `make test-bins`: 0.
- `make -i test`:
  - devel's eight failing commands (`test_k161_retained_create_parent`, `test_append_cohort`, `test_forward_once`,
    `test_report_session_apply`, `test_k190_cut`, `test_append_extent`, `test_append_prepare_batch`,
    `test_publication_persistence`);
  - and `test_txn_stack_frames`, until the new helper's row: `host_link_txn_prepare` 21,104 over the 8,192 default.
    With the row in place it is 0 on intel1 (`p3-frames-with-row.log`).
- `test_txn_prepare_batch_link`, `test_txn_prepare_batch_rename`, `test_txn_prepare_batch`, `test_make_test_recipe`,
  `gen_settings.py --check`: 0.
- Eight copies of the link test at once, three rounds: 0.37, 0.37 and 0.36 s per round (the provisional 3 s row).
- Harnesses that cut link, all 0 except `test_k161` (devel's): `test_k121_recapture`, `test_k189_still_local`,
  `test_prepare_cohort`, `test_namespace_leader_route`, `test_lookup_read_group`, `test_readindex_operation`.
- Mounted (FUSE present), all 0:
  - `test_k121_unlink_link`, `test_k121_dirop`, `test_k121_fwd`, `test_k106_inflight_live`;
  - K189: `split_existing unlink:between rename:between link:prepared`, `name_matrix root nested --families-ab`,
    `mkdir_exclusive`, `commit_aborted unlink`;
  - `test_k192_mknod_burst`, `test_k193_kind_errnos`, `test_k206_namespace_live`, `test_k231_open_unlinked`;
  - K205: `forward_cut`, `prepare_stopped`; `test_k209_late_prepare`.
- Sanitizers (`EFS_SAN_ONLY`), the same entries as pieces 1 and 2; no entry runs link: tsan `k165_report_wait
  read_sites_mkdir` PASS; asan `k206_namespace_size retained_namespace_audit k165_report_wait` PASS.

## Stack frames (gcc 14.3.1 on intel1, `-fstack-usage`, bytes)

| function | devel (`head2`) | fix `7ee61c7c8` | row |
|---|---|---|---|
| `server_raft_host_link` | 3,088 | 3,256 | (20,320, 21,504), unchanged |
| `host_link_txn_prepare` (new) | | 21,104 | (21,104, 22,528) new, provisional, gcc 14 on intel1 |
| `host_old_key_prep` | 480 | 480 | file default |
| `server_raft_host_rename_at` / `host_rename_txn_prepare` / `host_unlink_txn_prepare` | 10,344 / 21,632 / 21,168 | the same | unchanged |

`host_prep_dentry_value` is inlined in both builds.

The handler's frame grows by 168 bytes: `struct host_link_prep lp` lives on it while the helper runs. Its row was
measured when the handler still held more: devel measures 3,088 against the row's 20,320. The row does not rise; the
coordinator may lower it to the new measurement.

## Timing (intel1, `scripts/evidence/txnbatch/link_batch.py`)

Three loopback members on intel1, TCP, node 1 leads both groups, one mount on node 1; N=50 calls per case, one at a
time; three rounds, alternating devel (`head2`) and the fix (`p3`). Medians in ms (p10 to p90 of the middle round in
parentheses).

| case | devel 1 / 2 / 3 | fix 1 / 2 / 3 |
|---|---|---|
| L1: a file linked into a directory of its own group (one group, 6 PREPAREs) | 14.9 / 14.7 (13.2–18.0) / 14.7 | 7.3 / 7.3 (6.4–9.4) / 7.3 |
| L2: into a directory of the other group (two groups, 6 PREPAREs) | 16.0 / 16.7 (14.6–18.5) / 15.8 | 10.2 / 10.1 (7.9–11.3) / 10.0 |
| mkdir (control, not changed) | 2.4 / 2.5 / 2.5 | 2.4 / 2.5 / 2.3 |

L1 falls to half: its six serial waits in one group become one cohort and one wait. L2 falls by about 37%: the two
groups' entries still each wait for their own group's apply.

**Race** (every round, both trees): 40 names, two mounts (node 1 and node 2) link two different files to the same new
name at once. In each pair one call returned 0 and the other -1 EEXIST, the name held the winner's inode with
`st_nlink` 2 and the loser kept 1. Afterwards every name was unlinked, linked again and unlinked, and both files
unlinked, with no failure and no name left (a PREPARE left behind would answer BUSY).

**The driver was fixed during the run.** Its first version made all source files in one directory and sorted them by
their inode's group. A LOCAL directory puts every new inode on its own shard, so the loop waited until the directory
split: devel's first round took about 14 minutes, and the fix's first round was stopped after 7 minutes, still making
files (`bench-link-*-1.txt`; its gate script was stopped by pid). The driver now makes each group's files in that
group's directory and checks their group. All rows above come from the fixed driver (`bench2-link-*.txt`, sha256
`8d1ed793...a0af` on intel1). The committed file differs from that copy only by the wrapping of its docstring.

## Not verified

- The harness stubs `host_wait_refs`, the forward to a leader and the KV. A batch where one group answers OK and the
  other BUSY, or times out, is covered only by the mounted tests.
- No case forces a leader change inside the link's batch (`test_k205_prepare_stopped` and `forward_cut` pass).
- An expiry deadline on the inode (EINVAL before any PREPARE) is not a case.
- Timing is on intel1 only: leaders on one member, no forwarding, no HASHED directory.
- The new test and driver ran on Python 3.12 (intel1) and the Mac, not on 3.9. They use no f-strings, `match` or
  3.10+ syntax.

## Reproduce

```bash
python3 tests/test_txn_prepare_batch_link.py
python3 scripts/evidence/txnbatch/link_batch.py <built tree>   # make all efsd test-bins in that tree; N=50, RACE=40
```

Regenerate `EXPECTED` from a serial source: `git show c6440f028:src/server/raft_host.c > f.c`, then
`TRACE_ONLY=1 EFS_RAFT_HOST_SOURCE=f.c python3 tests/test_txn_prepare_batch_link.py`, and copy the `TRACE 0` lines.
