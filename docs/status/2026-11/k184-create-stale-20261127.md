# K184: a create answered STALE reaches the application as EIO (Nov 27 2026)

Verdict: **PASS for the fix on intel1, unmerged, not code-reviewed, full gate NOTRUN.** On devel, creating files in a
directory while it spreads can make `open(O_CREAT)` return `EIO` (the file may then appear anyway) and can let two
`O_EXCL` creators of one name both succeed. A load that does this failed in 10 of 10 runs on devel and in 0 of 10 with
the branch; three held-create cases fail without the fix and pass with it. These runs use fault builds that spread at 64
entries. The fix changes the server as well as the client. Row [K184](../k/K184.md): blocks alpha yes at the branch base
`1568fe404`; devel has since parked it as a known error (D67). Branch `claude/k184-create-stale-6585b1`: test and hook
points `71be5ced4`, fix `808af34d3`, a generated count and test tables `f3658be4c` (which also adds the run scripts) and
`b21158f92`.

## What an application sees on devel

Healthy cluster, several processes creating in one directory while it spreads (it has passed the spread threshold and
its entries are still moving).

| system call and condition | devel returns | POSIX expects | stored data | seen |
|---|---|---|---|---|
| `open(O_CREAT)` while other creates run | `EIO` | success, or `EEXIST` | the name can be created after the call failed | nuc: 1 of 2,080 creates; intel1 same shape: 0 of 63,815; split load: 5 of 3,158 (distinct names), 7 of 741 calls (shared names) |
| two clients `open(O_CREAT\|O_EXCL)` one name | success to both | one gets `EEXIST` | the name refers to one file only; what the other creator wrote is not reachable by it | split load: 9 names, in 4 of 5 shared-name runs; the held `same` case |
| any later create or `mkdir` on a mount, after an `EIO` caused by the split moving the name | `EBUSY` after 30 s, until unmount | success | none stored | the held `moved` case only |

The split load and the held cases use a fault build that spreads at 64 entries; the product threshold is 65,536, and no
rate was measured there. Devel's `docs/status/known-errors.md` parks a row only when no reproducer fails on demand and
nothing wrong stays stored. These results contradict both for K184: the split load fails on demand, and the first two
rows leave wrong state behind. Whether it stays parked is the coordinator's and the user's call.

## Cause

Every FUSE create is a retained create (`CREATE_RETAINED`): one op-id identity, pinned to the dentry shard the first
probe returned. The server may answer a submit STALE with `known=0` (no receipt: nothing terminal), at devel
`1568fe404` [raft_host.c](../../../src/server/raft_host.c) 19753 to 19760. The client stopped on anything but BUSY or NET
(`efs_fuse_create_resume_wait`, [namespace.c](../../../src/client/efs_fuse/namespace.c) 78 to 79), so FUSE returned EIO.
Three things answer STALE, read from the code:

| # | answered by (devel line) | when | right client action |
|---|---|---|---|
| 1 | route check, `raft_host.c` 19728 and 19435 | the directory went LOCAL to SPLITTING after the probe, so the name's dentry shard moved | the pinned identity can never be submitted again: end it durably, create under one new identity |
| 2 | PREPARE of the create transaction `host_hashed_create_txn` (22147), version or value check in [txn.c](../../../src/meta/txn.c) 432 and 518 to 528 | another operation changed the dentry or the shard's allocator between the read and the PREPARE | nothing is recorded: resend the same identity |
| 3 | session fenced | the mount's identity was revoked | terminal; `create_request_revocation` already does this |

**Which one was seen.** Both failures on the [K175 page](k175-scan-wait-20261127.md) logged
`raft-host: create ... rc=-14 ... hashed=1`. `hashed=1` is set only on the create-transaction branches of
`host_create_ex`; the route check returns before that line. So both were cause 2 (or an expiry birth, which that run
did not configure). The split load below, on devel, names the refused check: every STALE answer logged
`txn-stale-version ... expected=0 actual=1` (once per replica), and
- distinct names (5 of 5 runs): on the **child inode's row** (key kind 2). Another create in the same dentry shard
  had taken the same new inode number between this create's read of the allocator and its PREPARE;
- the same names from two mounts (5 of 5 runs): on the **dentry** (key kind 3). The name was created meanwhile.

**In system-call terms, on devel.** `open(O_CREAT)` on a healthy cluster returns `EIO` while other creates run in a
directory that is spreading. The abandoned request stays pending and the client resends it, so **the name can exist
after the error**: seen for all 5 `EIO` creates of the distinct-name load, and 2 s after the `EIO` in the `conflict`
case (in `moved` it stayed absent).

**A blind resend is wrong for cause 1.** The same identity stays unrecorded and STALE for ever.

**On devel cause 1 also blocks the mount, not only one create** (seen with the test below, unfixed tree). The
abandoned request stays pending, and the client's drain resends it about every 100 ms: 596 STALE submits in 60 s. Its
op-id stays the oldest unresolved one, so after the 16-slot window the mount's later identified operations wait 30 s and
fail with EBUSY (`create ... efs_rc=-13`, then `mkdir`: EBUSY; `opid-admission: BUSY oldest=14 next=30`), until the
mount is unmounted.

**A second POSIX defect, apart from the `EIO`; found by reading, then reproduced: two `O_EXCL` creators of one name
both succeed.** Two processes on two mounts call `open(O_CREAT|O_EXCL)` on one name; POSIX gives success to one and
`EEXIST` to the other; devel returned success to both. In a SPLITTING directory whose name lane is on the other Raft
group, an identified create of an **existing** name went on to the transaction, which read the dentry's version inside
itself and then replaced the live entry under that version (devel `raft_host.c` 22253 and 22330 to 22332; the
expiry-birth branch beside it requires an absent dentry and is not affected): a second `O_EXCL` creator succeeds. Seen in case `same` (the name then holds the second creator's bytes), and under load on devel: 9 names won
twice, in 4 of 5 contended runs. That the first file's inode is left orphaned is by reading only (not checked).

## Fix

**It is not only a client retry.** It changes the server and the apply path (+89 / -42 lines in `src` and `include`; the
log command `CREATE_REFUSAL` gains a verdict byte). **Do not take the client resend without the server changes.** By
reading devel, not run: after a shared-name conflict the resent create finds the name, goes to the transaction again
and replaces the other creator's entry (the `EIO` becomes two successes); after a moved route it resends until the 30 s
deadline and the mount stays blocked. The mutants below show that the branch needs each of its four parts.

1. Client, [namespace.c](../../../src/client/efs_fuse/namespace.c): `efs_fuse_create_resume_wait` resends the same
   identity on STALE as on BUSY and NET. A **terminal** STALE (`known=1`) on a request that was not revoked is reset and
   created once more under a new identity (`efs_fuse_create_at`).
2. Server, `server_raft_host_create_retained`: a submit whose pinned shard is no longer the name's shard, and which the
   proof shows unrecorded, writes a STALE receipt for the identity on the pinned shard (`host_create_refuse`, log
   command `EFS_MD_CMD_CREATE_REFUSAL`, now carrying the verdict, EEXIST or STALE). If the original CREATE applied
   first, its receipt wins and is returned. Log line: `create-retained route moved`.
3. [create.c](../../../src/meta/meta_apply/create.c) `efs_meta_apply_create_refusal`: an existing receipt wins; a
   pending transaction receipt of the same identity answers BUSY.
4. `host_create_ex`: an identified create of an existing name that would go to the transaction is refused with a durable
   EEXIST receipt first (then BUSY, so the resend replays it).
5. `host_hashed_create_txn`: the dentry must be absent or a tombstone when read (live: STALE), and its PREPARE requires
   those bytes unchanged.

`src/client/inode_rpc.c` is **not changed**. Adding `CREATE_RETAINED` to `stale_retryable` would resend a terminal
`known=1` STALE inside the RPC layer until the deadline; the layer already passes this type's BUSY and STALE to
`efs_fuse_create_resume_wait`, which sees `known`.

**Why it cannot create twice.** A resend with the same identity goes through the receipt probe first, and apply refuses
a second execution. A new identity is used only after the old one holds a durable STALE receipt, which no later submit of
the old identity can pass (the exception under "Limits"). A receipt probe also answers STALE for a sequence at or below
the session's acknowledged floor (K150); the client's `ack` is its oldest in-flight sequence minus one and a create
keeps its slot until it is complete (`opid_take_locked`, `opid_refresh_ack`, `opid_end` in `inode_rpc.c`), so the floor
never covers an incomplete create. By reading.
**Why it ends.** Same-identity resends are inside the existing 30 s inherited deadline (unchanged); the new identity is
used at most once, because a directory's layout moves a name once (LOCAL to SPLITTING; HASHED keeps the shard).

**Left as it was: the 1 ms sleep** in `efs_fuse_create_resume_wait`. No existing event fires when the server-side
conflict clears: `efs_client_opid_wait(1)` is the same 1 ms cap woken by unrelated slot events. An event wait needs the
server to hold the submit until the conflicting transaction intent resolves and answer then (the apply thread already
signals resolution to read waiters); that is a server change in `host_hashed_create_txn` and its PREPARE path, plus the
client dropping the sleep for STALE and BUSY answers that came from a held submit.

## Test

[`tests/test_k184_create_stale.py`](../../../tests/test_k184_create_stale.py) (`make test-long`): 3 TCP members, 2
mounts, fault daemon, directories spread above 4 entries with their migration held. One create of mount `a` is held at a
server FIFO, mount `b` changes the directory, the create is released. Hook points (fault builds only):
`EFS_FAULT_CREATE_HOLD_RETAINED_FILE`, `..._TXN_FILE`, `..._CAPTURED_FILE`.

| case | change while held | asserted |
|---|---|---|
| `moved` | the LOCAL directory goes SPLITTING | success; server logged the sealed route |
| `conflict` | another name of the same lane is created (allocator moved) | success; the client saw `rc=-14 probe=0` |
| `same` | the same name is created | `a` gets EEXIST, the other file's bytes stay |

All three also assert the exact listing, contents, distinct inodes and identical replicas. Unit cases:
`test_k184_create_refusal` in [`tests/test_meta_apply.c`](../../../tests/test_meta_apply.c);
STALE retry, bound and terminal cases in [`tests/test_create_admission_wait.py`](../../../tests/test_create_admission_wait.py);
moved-route cases in [`tests/test_retained_create_authority.py`](../../../tests/test_retained_create_authority.py).

## What was run

Host intel1: 8 cores, 15 GB, Linux 6.12.0-211.67.1.el10_2.x86_64, gcc 14.3.1, Python 3.12.15, run directory on the
local home volume. 3 members on loopback TCP, buffered FUSE mounts, quota 1 GiB per member (4 GiB for the split load),
fault daemon `tests/faults/efsd`. One run at a time. sha256 prefixes, `tests/faults/efsd` / `efs-fuse`: devel
`0dbd82a2bf2f3c96` / `9e5988ba27a74155`, hooks `5e38c477902dec5d` / `34bbbd99a0f9cddf`, fix `c5f0a030e9862cd6` /
`1a871d2112347613`, `f3658be4c` `7cfe420342cb6412` / `062d282a317fd023`. Trees: devel `1568fe404`, hooks `71be5ced4`
(devel plus test and hook points), fix `808af34d3`.

| series | tree | result |
|---|---|---|
| held cases, one cluster each | hooks | 3 of 3 fail: `moved` EIO; `conflict` EIO; `same` the second `O_EXCL` create succeeds and replaces the file |
| held cases | fix | 20 of 20 runs pass (10 of them timed: 4.7 to 6.8 s) |
| mutants of the fix, each on its case | fix | 4 of 4 fail it: no STALE resend (EIO), no new identity (EIO), no EEXIST refusal (EBUSY), no live-dentry check (overwrite) |
| `test_meta_apply`; 253 daemon-less Python files that read the touched sources; `test_create_retry_identity` | fix | all rc 0 |
| K136 removed parent, K138 split admission, K154 foreign retry (3) and prepared retry (2), K48 readdir, W130 dir fault | fix | 9 of 9 pass |
| `make test` | `f3658be4c` | see below |

`make test` found two gaps, both fixed on the branch: the generated fault-hook count in `include/efs/settings.h` was
stale, and `test_k150_reader_guard` did not list the new receipt-key site in `create.c` (listed, guard rerun: PASS).
It ran in a private network namespace with `-i`; the four FUSE tests that a mount refusal stopped there
(`test_k38_swept_hint_live`, `test_k90_unmount_enospc`, `test_k102_removed_inode_flush`, `test_b6_room_claimant`)
pass outside it. NOTRUN or skipped inside `make test`: `test_direct_io_required` (its FUSE mount is refused in the
namespace; not rerun outside), every RDMA run (no usable device), the cluster stop and remount scripts (repository
absent), RDMA Memcheck (no valgrind headers), and one skipped case in `test_soak_symlink_probe`. `make test` ran at
`f3658be4c`; at the head only the guard that had failed was rerun.

**K175 stress shape** ([`stress.py`](../../../scripts/evidence/k175/stress.py), 8 writers, 8 statters, 60 s a run,
spread above 64 entries). It seeds 100 files first, so the directory has spread before the load starts.

| tree | runs | creates | create errors | STALE submit answers | `open` p50 / p99 / max per run, ms |
|---|---|---|---|---|---|
| devel | 20 | 63,815 | 0 | 0 | 68 to 71 / 166 to 197 / 216 to 363 |
| fix | 20 | 63,753 | 0 | 0 | 66 to 71 / 171 to 204 / 207 to 362 |

No run in either tree met the answer, so these figures say nothing about the fix beyond unchanged latency.

**Split load** ([`split_stress.py`](../../../scripts/evidence/k184/split_stress.py)): 40 directories, 160 names each, 8
writers on 2 mounts, so each directory spreads while creates run. `unique`: distinct names. `contended`: every name is
offered by both mounts with `O_EXCL`. A run stops at its first error other than EEXIST, so devel did less work.

| tree, mode | runs failed | creates ok | EEXIST | EIO | names won twice | STALE submit answers | routes sealed |
|---|---|---|---|---|---|---|---|
| devel unique | 5 of 5 (after 2 to 9 directories) | 3,153 | 0 | 5 | 0 | 5 | none exists |
| devel contended | 5 of 5 (first directory) | 382 | 352 | 7 | 9 | 7 | none exists |
| fix unique | 0 of 5 | 32,000 | 0 | 0 | 0 | 79 | 7 |
| fix contended | 0 of 5 | 32,000 | 32,000 | 0 | 0 | 1,145 | 16 |

In all 20 runs the listing had distinct inodes, every successful name was present and the three replicas ended
identical.

Raw captures (442 MB, not in Git): `/Users/mike/efs-artifacts/k184-20261127/`, manifest `SHA256SUMS` with sha256
`84979be50aaa56e9fadcdda456b8abc1cbf1cb39204091f2e92ffbeb417853eb`. The committed runner is its last version; the
devel stress series ran an earlier one whose count of failed-create log lines was wrong (that count is not used here).

## Reproduce

Linux with FUSE, gcc, unprivileged user namespaces (unit series), free ports 18700 to 18799. `R` holds `src/devel`
(`git archive 1568fe404`), `src/hooks` (`71be5ced4`), `src/fix` (the branch head) and a copy of
[`sliced.sh`](../../../scripts/evidence/k184/sliced.sh). Daemon ports come from
[`run.py`](../../../scripts/evidence/k184/run.py); series from [`intel1.sh`](../../../scripts/evidence/k184/intel1.sh);
the split load is [`split_stress.py`](../../../scripts/evidence/k184/split_stress.py).

```bash
for t in devel hooks fix; do (cd $R/src/$t && make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd); done
```

```bash
bash $R/src/fix/scripts/evidence/k184/intel1.sh $R before && bash $R/src/fix/scripts/evidence/k184/intel1.sh $R after-eio
```

```bash
bash $R/src/fix/scripts/evidence/k184/intel1.sh $R det && bash $R/src/fix/scripts/evidence/k184/intel1.sh $R long
```

```bash
bash $R/src/fix/scripts/evidence/k184/intel1.sh $R unit && bash $R/src/fix/scripts/evidence/k184/intel1.sh $R mutants
```

```bash
for t in devel fix; do bash $R/src/fix/scripts/evidence/k184/intel1.sh $R stress $t 20; done
```

```bash
for t in devel fix; do bash $R/src/fix/scripts/evidence/k184/intel1.sh $R load $t 5; done
```

On the branch head, then the four FUSE tests outside the namespace:

```bash
unshare -rn sh -c 'ip link set lo up; make -i test'
```

```bash
for t in test_k38_swept_hint_live test_k90_unmount_enospc test_k102_removed_inode_flush test_b6_room_claimant; do python3 scripts/evidence/k184/run.py tests/$t.py; done
```

Cleanup: every run stops its own daemons and mounts; remove `R`.

## Limits

- The split load makes directories spread at 64 entries (`EFS_FAULT_DIR_SPREAD_MIN`, fault builds); a product build
  spreads at 65,536. The failure rate on a product build was not measured.
- The K175 stress shape never produced the answer on intel1, so the nuc failure rate was not remeasured. Create
  latency was not recorded in the split load.
- A create that ends in EBUSY at the 30 s deadline stays pending and the drain resends it, so the name can appear after
  the application got an error (`efs_pending_create_queue`; the same on devel after BUSY or NET). By reading.
- With a folder expiry policy (births), an old-route submit is a transaction; a PREPARE that arrives after the seal is
  not refused by an existing receipt (`prepare_reduce_rec` does not read receipts). The existing births refusal has the
  same gap. By reading; not reproduced.
- Pre-existing, by reading, not changed: the log-command create applies with the layout the command carries, without
  comparing it with the parent's current layout, and does not check pending transaction intents on the dentry.
- Continuous conflicts on one name's shard for 30 s would end in that EBUSY; no run provoked it.
- `host_fwd_create` forwards without the pinned route when a member does not host both groups (not the case with 3
  members).
- Not run: RDMA, ORCD hosts, the full gate, any other host. The Python tests and scripts were only compiled with
  Python 3.9 (macOS), not run with it.
