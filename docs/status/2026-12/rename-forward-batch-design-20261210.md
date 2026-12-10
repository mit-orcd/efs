# Design: one forward per group for rename() PREPAREs

Dec 10 2026. Design for [K290](../k/K290.md) (open, does not block alpha 1.0,
[D100](../decisions.md#d100--k290-does-not-block-alpha-10-user-dec-10)), a gap left by [K243](../k/K243.md). Design only, nothing built,
nothing run. Read from devel `60b35fa80` (`src/` is the same at `cac63f306`); line numbers are `src/server/raft_host.c` unless
another file is named. Counts for today come from
[the measurements](metadata-rounds-20261210.md).

## The problem in POSIX terms

`rename("a/x", "b/y")`, with `a` and `b` in different Raft groups and the two group
leaders on different members, returns 0 and leaves the right result, but waits for
8 log commits in a row instead of 3 (35 ms against 17 ms on amd). On a member that
leads neither group it waits for 11 (86 ms, slower disk). Nothing stored is at risk.

## Expected result

Sequential commit waits before `rename()` returns, for the measured shape (a file,
across directories, new name absent, 8 PREPAREs, 4 per group):

| The member running the call leads | Today (measured) | After step 1 | After step 2 |
|---|---|---|---|
| both groups | 3 | 3 | 3 |
| one group | 8 | 5 | 3 to 4 (waits overlap) |
| neither | 11 | 5 | 5 |

Forwarded PREPARE proposals per rename: 0 / 4 / 8 today, 0 / 1 / 2 after step 1.
The "after" columns are derived from the source, not measured.

## 1. The change

**The fix, in the shared flush** (why forwards are serial today: section 3). In `host_command_cohort_flush`, when the next
item's group is not led here and the item is a PREPARE, collect every later PREPARE
of that group in the cohort and forward them as one `EFS_MD_CMD_TXN_BATCH` entry.
This is what `utimensat()` already sends (`host_mtime_prepare`, 23567). Reuse
`host_txn_batch_init` (22062) with `cohort=0`, `host_txn_batch_add` (22119) and
`host_txn_batch_flush` (22176); they need forward declarations. The forwarded
entry's index is copied into every merged item's `host_idx_ref`, so
`host_wait_refs` and every caller stay as they are.

- Led items are not touched, so a member that leads both groups behaves as today
  (8 entries, one `fsync()`).
- The merged entry is built inside the flush, not put into a cohort slot, so the
  2560-byte slot limit does not apply to it. At most 8 slots, about 20 KB, under
  `HOST_TXN_BATCH_BYTES` (256 KiB).
- Merge only PREPAREs for which `host_prepare_resendable` (5997) is false. All of
  rename's are. A batch is resendable only if every member is, so merging a
  resendable PREPARE with another would take its K205 resend away.
- Merge only items of one transaction id (`txn_batch_frame_check` does not require
  it, but `server_raft_host_prepare_txid` reads only the first member's), and never
  move a PREPARE ahead of a non-PREPARE item of the same group.
- Order inside one group is kept. Order between groups changes, and nothing needs
  it: K243's own note says only the order inside a group matters.

**Why not in `host_rename_txn_prepare` only.** That means redirecting about 25
`host_prep_*` calls into a batch, and fixes one caller of six (section 5). The one
thing it would do better: the cohort flushes at 8 items, so a rename with more than
8 PREPAREs (9 over an existing file, 13 to 54 for a directory) still sends one
forward per non-led group **per 8 PREPAREs**, not one in total.
`HOST_CMD_COHORT_MAX` stays as it is.

**Callers reached.** `host_rename_txn_prepare` (28151) has one caller,
`server_raft_host_rename_at` (28996). The flush is reached by every cohort user:
the PREPARE paths of create, mkdir, rmdir, unlink, link, rename and the append
close, which the merge changes; and RESOLVE in `host_txn_commit_ex` and
`host_resize_resolve_at`, close-step retirement and the publication paths, whose
items are not PREPAREs and are not merged.

**Parallel.** Today the two groups are ordered only by the calling thread: the
forward inside `host_propose_mode` blocks. The protocol needs all PREPAREs applied
before DECIDE, in no order between groups. A proposal to a led group returns
without waiting for the quorum, so proposing **all led items first, then the
forwards** overlaps the two for free (step 2). The leader's own `fsync()` at
`host_report_release` still happens before the forward starts, so the overlap is
partial. With neither group led, running both forwards at once needs a
non-blocking forward; I found none and do not design one.

## 2. DECIDE and RESOLVE

DECIDE stays: it is the commit point, one commit, forwarded when the coordinator
group (picked by hash of the transaction id) is not led here.

The two RESOLVEs are already one entry per group (`host_txn_commit_ex`, 22279).

- **In parallel, still before the reply: yes.** Step 2's led-first order does it.
- **After the reply: no. Not safe, leave it.**

If RESOLVE has not applied when `rename()` has returned 0, **reads are right on any
mount**, because handlers ask the coordinator for the decision:

| Call | What it sees | Source |
|---|---|---|
| `stat()` of old / new name | ENOENT / the moved file | `dent_get_tx`, `src/meta/meta_apply/lookup.c:207` |
| `stat()` of the file or a parent | new ctime, mtime | `inode_read_tx`, `lookup.c:47`; a result that asked the coordinator is not cached (`stat_ask_coord`, `attr.c:71`), and an intent write bumps the inode revision (`ino_dirty`, `src/kv/kv_lsm.c:1066`) |
| `readdir()` | new name listed, old not | `dir_scan_one_tx`, `readdir.c:205` |
| `open()` of the new name | succeeds; the moved file carries no exclusive intent, so `lease_open_guard` (`src/meta/session.c:718`) does not answer EBUSY | |

**Changes are not all right.** Apply cannot ask a coordinator and reads plain rows,
so a change to the new name right after the reply depends on its path:

| Next call | What happens | Source |
|---|---|---|
| `unlink()` of the new name, a regular file with one link, same group | the guarded entry's plain lookup misses and answers "victim moved"; the client looks up again and retries until RESOLVE applies | `namespace.c:186-191`; `EFS_INODE_RPC_MOVED` at 8625 |
| `unlink()` of the new name, a **symlink** or other non-regular file, same group, name absent before | no guard (`host_ug_capture_own` guards only regular files), so apply calls `efs_meta_apply_resolve`, misses, and returns **ENOENT** for a name `stat()` just showed. POSIX wants 0 | `namespace.c:199`; the comment after 2210 says NOT_FOUND reaches the caller |
| `open(old, O_CREAT)` | EBUSY from `create_name_busy`, retried: right result, slower | `create.c:70` |
| `unlink()` through the transaction path (across groups, 2+ links), `rename()`, `rmdir()`, `link()` | expected to meet the standing intent at PREPARE; **not traced** | |

So replying before RESOLVE would need every apply-side reader of a name shown to
refuse on a pending intent, and at least one does not. It would also drop the
RESOLVE result from `rename()`'s return, which includes it today
(`host_txn_commit_ex`). Leave it. All of this is read from the source, not
reproduced.

**K283.** Nothing in this design changes `host_resolve_shards`, `host_fin_one` or
`host_pins_finish`, where [K283](../k/K283.md) plans its own change. The commit step
here is `host_txn_commit_ex`, whose RESOLVEs go through the cohort flush; it only
queues work for the finisher (`host_fin_add`), and that does not change.

## 3. What K243 batched, and why forwards fell outside it

K243 stopped `rename()` proposing one PREPARE, waiting, then the
next. The handler now puts every PREPARE into a command cohort
(`host_command_cohort_add`, 21710) and waits once. It did not merge entries: each
PREPARE is still its own Raft entry. What entries share is the `fsync()`, and only
where this member leads the group: `host_command_cohort_flush` (21670) takes the
longest run of items whose group it leads under one disk sync hold, and for any
other item takes exactly one (`if(end==i)end=i+1`, line 21689). For that item
`host_propose_mode` forwards to the other leader and blocks until that leader has
committed, applied and answered. So four PREPAREs for a non-led group are four
round trips, one after another. K243 was timed with one member leading the groups,
where this cannot show; its page lists "leaders on different members" as not
measured.

## 4. What must not change

| Property | Why the change keeps it | Test today |
|---|---|---|
| Atomic `rename()`: all PREPAREs applied before DECIDE | `host_wait_refs` still runs over every item before DECIDE | `test_txn_prepare_batch_rename`; `test_k189_commit_aborted` (call held between PREPARE and COMMIT until recovery aborts) |
| Same, across a **crash** between PREPARE and DECIDE | unchanged: recovery aborts by transaction id | **none found** that kills a member there for `rename()` (step 3) |
| EBUSY / ESTALE verdicts reach the proposer | the leader waits for apply and returns the entry's verdict as the submit rc (comment in `host_propose_wait_idx_impl`, 7055) | `test_txn_batch_apply`, `test_txn_batch_mixed`; forwarded batch refusal reaching the proposer: `test_pub_unit_forward_abort` (publication only) |
| One member refused | see below | `test_txn_prepare_batch_rename` (led groups only); forwarded refusal of a rename: **none** |
| Retry receipt (I16) | still one `REDUCE_OPID` PREPARE in the destination group, applied by the same `apply_txn_cmd` | `test_txn_prepare_batch_rename` (present in the PREPARE list), `test_k189_commit_aborted` (resend) |
| K126: a late rename must not remove a replaced destination | PREPAREs and the DECIDE guard are byte for byte the same | `test_k126_rename_guard` (test-long), `test_k126_victim` |
| K165 pins, K149 victim read order, K166 sequences, K221 | before or outside the flush | `test_k165_pin_source`, `test_k165_drop_faults`, `test_k149_rename_victim_order`, `test_k166_rename_dseq`, `test_k221_rename_unlinked_dest` |
| K209 accounting | publication PREPAREs do not go through the cohort merge: not touched | `test_k209_late_prepare` |
| K205 resend | resendable PREPAREs are not merged | `test_k205_prepare_stopped`, `test_k205_utimens_stopped` |
| Cohort order and verdict ids, stack frames | | `test_prepare_cohort`, `test_cohort_oversize`, `test_append_cohort`, `test_prepare_wait_progress`, `test_txn_stack_frames` |

**One entry refused.** `apply_txn_batch_cmd` (4034) runs every member even after
one is refused and returns the first non-OK verdict; the others' intents stand. The
proposer gets that verdict, proposes nothing further, and `rename()` drops every
part by transaction id (`host_drop_parts`), never reaching DECIDE. Today's led
path already has this shape (all proposed, verdicts read afterwards). What is new:
after a forward whose reply is lost, up to 4 intents instead of 1 may land after
the drop, and wait for recovery (about 5 s of EBUSY on those names). Admission on
the leader refuses a batch or a single PREPARE alike. The publication stage hint
applies only to publication PREPAREs.

## 5. Other calls with the same shape

All six namespace transactions put PREPAREs into the same cohort, so by source
**all of them forward one at a time** for a non-led group:

| Transaction | PREPARE function | Uses the batch today |
|---|---|---|
| create (hashed directory) | `host_create_txn_prepare` (24379) | no |
| mkdir across groups | `server_raft_host_mkdir` (24735) | no |
| rmdir | `server_raft_host_rmdir` (25407) | no |
| unlink: file with 2+ links, or across groups | `host_unlink_txn_prepare` (25841) | no |
| link | `host_link_txn_prepare` (27792) | no |
| rename | `host_rename_txn_prepare` (28151) | no |
| utimensat, truncate marks, append reservation, publication | `host_txn_batch_*` | yes |

Only rename showed in the measured table because `unlink()`, `mkdir()` and
`open(O_CREAT)` there took their single-command paths (one entry, no PREPARE).
Their transaction paths were not measured, and I have no commit counts for them.

## 6. Failing-first test

Count forwarded proposals for one cross-directory rename where this member leads
one group. `tests/test_txn_prepare_batch_rename.py` already makes one group a
follower (`cs[i].follower`) and routes every proposal through a stub
`host_propose_mode`: add a count of calls for the follower group and require **1**.
On devel it is **4** for the 8-PREPARE case (line 21689 takes one item). The stub's commands are not real
PREPARE encodings (their first two bytes are a sequence number), so the harness
must give them the PREPARE tag, slice in the batch builder and unpack a batch when
it records the PREPARE list. Its order table is strict across groups and will need
to compare per group (at step 1 already, if a case interleaves the groups).

## 7. Build order

Each step lands alone.

1. Merge forwarded PREPAREs in `host_command_cohort_flush`, with the test above
   red then green, plus a unit case in `test_txn_batch_apply` for the kinds rename
   puts in one entry (`REDUCE`, `REDUCE_ADD`, `REDUCE_INO`, `REDUCE_OPID`, `GUARD`,
   `EXCL`, `EXCL_VALUE`), which I did not find covered together. Rerun the other
   cohort harnesses and the mounted K126, K165, K189, K205, K221 commands. This is
   the main cost of changing the shared flush: 13 test files mention the cohort, and
   those that cut the flush out of the source will need the batch builder and
   `host_prepare_resendable` cut out with it.
2. Propose led items before forwarded ones in the same flush (also orders the
   RESOLVEs). Compare the rename test's PREPARE list per group.
3. Mounted test: split leaders, one group refuses the forwarded batch (EBUSY from a
   held intent): `rename()` ends with the usual errno, both directories unchanged,
   no intent left. And kill the running member between PREPARE and DECIDE: after
   recovery exactly one of the two names exists.

Measure with `scripts/evidence/meta-rounds/run.py` (placements `split`, `dual`,
`neither`) before and after steps 1 and 2.

## Not checked

Nothing was built or run for this page. Not examined: HASHED parents; a leader
change while a merged entry is in flight; whether two overlapping renames are
refused more often; `host_dir_migrate_txn` and the expiry transactions, which
also call the `host_prep_*` helpers; whether the append close puts several
transactions into one cohort. Step 2 changes which group's verdict is read first
when both refuse (EBUSY against ESTALE).

Checked by source: the design changes none of `host_resolve_shards`,
`host_fin_one` or `host_pins_finish` ([K283](../k/K283.md)).

One thing for the tech lead, read from the source and not tested: the symlink
ENOENT in section 2 does not need the change proposed here. Between DECIDE and the
RESOLVE proposal today, another mount can already see the new name, and an
`unlink()` ordered ahead of the RESOLVE would take that path.
