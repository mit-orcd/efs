# K184: a create answered STALE reaches the application as EIO (Nov 27 2026)

Verdict: @VERDICT@ Row [K184](../k/K184.md) (blocks alpha: yes). Branch `claude/k184-create-stale-6585b1`, cut from
devel `1568fe404`; test and hook points `71be5ced4`, fix `808af34d3`. Unmerged, not code-reviewed, full gate NOTRUN.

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
`raft-host: create ... rc=-14 ... hashed=1`. `hashed=1` is set only on the create-transaction branch of
`host_create_ex`; the route check returns before that line. So both were cause 2 (or an expiry birth, which that run
did not configure). Which of the two PREPARE checks refused was not traced.

**A blind resend is wrong for cause 1.** The same identity stays unrecorded and STALE for ever.

**On devel cause 1 also blocks the mount, not only one create** (seen with the test below, unfixed tree). The
abandoned request stays pending, and the client's drain resends it about every 100 ms: 596 STALE submits in 60 s. Its
op-id stays the oldest unresolved one, so after the 16-slot window the mount's later identified operations wait 30 s and
fail with EBUSY (`create ... efs_rc=-13`, then `mkdir`: EBUSY; `opid-admission: BUSY oldest=14 next=30`), until the
mount is unmounted.

**A second defect, found by reading, that the resend would have met.** In a SPLITTING directory whose name lane is on
the other Raft group, an identified create of an **existing** name went on to the transaction, whose birth PREPARE took
the dentry's version at that moment and replaced the live entry (devel 22253 and 22330): a second `O_EXCL` creator
succeeds and the first file is orphaned. See case `same` below.

## Fix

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
the old identity can pass (the exception under "Limits").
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

@RUN@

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
bash $R/src/fix/scripts/evidence/k184/intel1.sh $R before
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

Cleanup: every run stops its own daemons and mounts; remove `R`.

## Limits

@LIMITS@
- With a folder expiry policy (births), an old-route submit is a transaction; a PREPARE that arrives after the seal is
  not refused by an existing receipt (`prepare_reduce_rec` does not read receipts). The existing births refusal has the
  same gap. By reading; not reproduced.
- Pre-existing, by reading, not changed: the log-command create applies with the layout the command carries, without
  comparing it with the parent's current layout, and does not check pending transaction intents on the dentry.
- Continuous conflicts on one name's shard for 30 s would end in EBUSY.
- `host_fwd_create` forwards without the pinned route when a member does not host both groups (not the case with 3
  members).
- Not run: Python 3.9, RDMA, ORCD hosts, the full gate, any other host.
