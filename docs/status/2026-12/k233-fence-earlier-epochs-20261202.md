# K233: a second `fence` cleans the epochs before it (Dec 2)

[K233](../k/K233.md), [K205](../k/K205.md), [cleanup page](k205-cleanup-refused-shard-20261201.md).

**Verdict: PASS for the forced order (devel exits 0 with the earlier epoch's step still refused, the change exits 1 and
then cleans), for the unit harness (red before, green after, 2 mutants) on `intel1`; gate hosts, `make test-all`,
RDMA, a revoke with many epochs NOTRUN.** Base: devel `ec752fca7`.

## The case in POSIX terms

An operator kills a mount that holds append reservations and runs `efs-mgmt raft-session <node> fence <uuid>`. One
metadata shard refuses the cleanup step (a certified "another session's OPEN append"): the tool exits 1 and names the
shard. The operator runs `fence` again. On devel it exits 0 after 0.1 s, as for a finished revoke, while the step of
the first fence is still refused and its rows (leases, append reservations, under the session's epoch 1) are still
there: another mount's `write()` with `O_APPEND` to such a file can keep returning -1 `EIO` after about 26 s, and only
`cleanup-leases` / `cleanup-appends <uuid> 1 <shard>` removes them. Nothing on disk is wrong; the exit status says
"done" when it is not.

Cause: each fence opens a new epoch (`BEGIN`: epoch + 1) and `efs_session_revoke` cleaned only `old_epoch = epoch - 1`.
After two fences the rows under epoch 1 belong to neither.

## The change (`src/common/session_revoke.c`, one loop)

The cleanup stage runs for every epoch from 1 to `old_epoch`, oldest first, on the touched shards (the session's
`touched` bitmap is kept across fences). A clean epoch costs one probe per word and group (the probe names the shards
that owe nothing). The first epoch that fails or has a refused shard ends the loop, and `res->old_epoch` is that epoch,
so the report's resume line names the epoch `cleanup-leases` / `cleanup-appends` need. A first fence is unchanged
(epoch 1 only). Not changed: a refused shard still costs the 20 s certified wait once per fence.

## Evidence

Forced reproducer: `scripts/evidence/k205/cleanup_starve.py` (`make efsd efs-fuse efs-mgmt tests/faults/efsd`, then
`EFS_EVIDENCE_PORTS=18700-18799 python3 scripts/evidence/k205/cleanup_starve.py`, about 90 s, `intel1`, 3 loopback
members, TCP). Same script, devel sources against the change:

| step | devel | change |
|---|---|---|
| first fence, shard held | exit 1 after 20.1 s | exit 1 after 20.1 s |
| second fence, shard still held | **exit 0 after 0.1 s** | exit 1 after 20.1 s |
| third fence, hold released | exit 0 after 0.1 s | exit 0 after 0.1 s (epoch 1 cleaned) |

In this run the blocked mount's `write()` to F2 returned 4096 after 0.0 s on both (the first fence had already cleaned
F2, the hold is on F1's shard): the `EIO` after 26 s of the row text was not reproduced by this order, the exit status
is. Unit: `tests/test_session_revoke_parallel.py` gains a session at epoch 3 whose epoch 1 owes one shard: both epochs
are probed, the shard is cleaned once, a refusal at epoch 1 stops the loop (epoch 2 not asked) and the report names epoch
1. Before (devel `session_revoke.c`) it fails on the cleaned-shards assertion; after it passes. Mutants refused: only the
newest epoch cleaned. A mutant that does not stop at a refused epoch is equivalent (a refusal already fails the stage).

## Not covered

A mount's `write()` blocked by an epoch-1 reservation, before and after the second fence (the reservation needs the
refused shard to hold an OPEN row of the dead session; this order cleaned them with the first fence). Sanitizer entries,
gate hosts, many epochs (each costs a probe round), RDMA.
