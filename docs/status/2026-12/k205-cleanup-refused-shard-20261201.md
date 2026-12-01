# K205 follow-up: one refused cleanup shard of a session revoke (Dec 1)

[K205](../k/K205.md), [K129](../k/K129.md), [K42](../k/K042.md). Correction to one paragraph of the
[append page](k205-append-once-20261201.md).

**Verdict: PASS for the forced order (devel fails it, the fix passes), for 20 rounds beside a live appender and for the
unit tests and mutants; the full unit run is in "Results"; gate hosts, `make test-all` and a revoke with many refused
shards NOTRUN.** Baseline `72dcdf81f` (devel `59783a5de` plus a test-only hold that can name one shard, and the
script); fix `5fc5684f0`. One later change to product code, not in the runs below unless named: the
client's new `efs: session cleanup refused` line prints the revoke's old epoch (`res.old_epoch`) where `5fc5684f0`
printed the mount's own session epoch; the two differ only if another coordinator fenced in between.

## What failed, in POSIX terms

Mount A has appended to files F1 and F2 and is killed with data it never published. The operator runs
`efs-mgmt raft-session <member> fence <A>` to release it. The files' inodes are on different metadata shards. If the
server keeps refusing the cleanup of F1's shard for 20 s:

| | devel | fix |
| --- | --- | --- |
| `fence` | exit 1 after 20.1 s, names F1's shard only | the same, and one `session cleanup refused` line per shard left |
| mount B, `write()` with `O_APPEND` on F2 | -1 `EIO` after 26.0 s, nothing stored, file size unchanged | returns 4096 at once |
| a second `fence` (refusal still there), a third (gone) | exit 0 in 0.1 s each; F2 still refused | exit 0; F2 already free |
| what ends the `EIO` | `raft-session cleanup-appends <A> <old epoch> <F2's shard>` | not needed |

POSIX expects the append to succeed once the dead writer has been fenced. On devel F2 stayed refused until the
operator ran the per-shard command; its two arguments are on mount B's `append-foreign-open` line (`epoch=`, `shard=`).
Nothing automatic ends it ([K129](../k/K129.md), D59: a killed mount waits for the operator). On devel
`cleanup-leases` for F2's shard, run first, still showed the reservation at the query that followed it at once.

Cause: the cleanup stage took no further unit after any failure, and a unit stopped at its first refused shard
(`sess_stage_worker`, `sess_item_step` in [session_revoke.c](../../../src/common/session_revoke.c)). A shard not
visited keeps the dead session's leases and open reservations. This order is older than K205's 88-byte lane row: that
change did not touch this file.

F1 itself was released in the forced run on both trees. By reading: F1's lease step ran (only its append step is held),
and deleting a lease queues a close step ([session.c line 977](../../../src/meta/session.c)), which releases a revoked
owner's last reservation.

## Change

In the cleanup stage only, a shard that ends on a certified refusal (a `BUSY` the server marks as having changed
nothing) no longer stops the stage: the unit goes on to its next shard and the workers take the next unit.

* Anything else still stops it as before: no answer, no leader, a `BUSY` whose outcome is unknown, any other error.
  That failure is then the one reported, and the shards not tried are not listed.
* The fence stage still stops at its first failure, so `FINISH` never follows a partial fence.
* No wait is longer and no timer is new. After one refusal has used its 20 s, a step that begins later is tried once:
  its certified refusal is its answer. A step already waiting keeps its 20 s.
* The revoke still fails (exit 1, the same `session cleanup incomplete` line). It adds
  `session cleanup refused: epoch=<E> shard=<S>` per shard left (`efs: ...` and `refused=<n>` from a mount's unmount).

Duration of a failed revoke, by reading: about 20 s plus the steps in flight before; now up to about 40 s (a step begun
just before the first refusal) plus one request for each remaining refused shard over 16 workers. Progress is reported
only for units cleaned whole, so if every remaining shard is refused, the stop tool's 30 s no-progress window runs over
that last part; the stop has failed either way. Not measured with many refused shards (unit test with a fake budget
only).

A step that is tried once may be refused by a wait that would have passed in milliseconds. Before the change that shard
was not tried at all once the stage had stopped.

## Results

`intel1` (x86-64, 8 CPUs, Rocky, gcc 14.3.1), three daemons and the mounts on loopback, TCP, `--quota 1G`,
`--writers 2`, ports 18700 to 18799, `tests/faults/efsd` (fault hooks), stores under `$HOME`.

* Forced order, [cleanup_starve.py](../../../scripts/evidence/k205/cleanup_starve.py), one run per tree: the table.
  The refusal is injected (`EFS_FAULT_APPEND_HOLD_FILE` reading `cleanup <shard>`). An evidence script, not part of
  `make test` or `make test-long`.
* The same script with `natural 20`, no hold: mount B appends to F1 without pause; each round a new mount publishes on
  F1, leaves one unpublished record on F2 and is killed. devel: the first fence cleaned 20 of 20 (0.14 to 0.48 s), B
  appended 195 records, no call failed. Fix: 20 of 20 (0.12 to 0.48 s), 184 records, none failed. A live appender at
  this rate (1 to 10 appends during a fence) did not produce a refusal.
* Existing live tests on the fix: `test_k42_peer_stop_open.py` PASS, `test_k129_dead_appender.py` PASS.
* `test_session_revoke_parallel.py` (600 shards): a refused shard in the middle of the first unit and one far later,
  every shard refused, a stopping failure after a refusal, an uncertified `BUSY`, one and 16 workers.
  `test_session_cleanup_cli.py`: the try-once rule.
* [cleanup_mutants.py](../../../scripts/evidence/k205/cleanup_mutants.py): 11 of 11 mutants refused (Mac).
* Sanitizers: @SAN@ Run by hand: `test_session_cleanup_cli.py`'s client half PASS with AddressSanitizer and UBSan; its
  server half is refused on devel too, by AddressSanitizer (stack use after return, `server.c:108`) and by UBSan
  (`server.c:47`, null member address).
* Full unit run: @MAKETEST@

## Correction to the append page

Its paragraph "To be refused only because of `bar_gen`, a step needs another client to set and clear a bar ... and to
leave every other captured row identical" is most likely wrong. By reading `append.c`, every change of a lane's bar
writes or deletes the file's append cursor row in the same transaction, and the two cleanup transactions that compare
lane rows compare that row too, so a bar-only change is not one a real transaction makes. No run forced or showed it.

## Left as found (not changed)

* A later `fence` reports success while rows of an earlier epoch remain (measured above): it cleans only the epoch it
  has just ended. The header and a code comment said a later fence resumes a failed cleanup; they and the runbook are
  corrected. `test_k42_peer_stop_open.py` round 2 says the operator's fence "completes" the cleanup and asserts only
  its exit status.
* By reading: within one shard, if the release of one file's open reservation is refused, the shard's other files are
  not reached (`efs_meta_append_session_next` takes the first file); a shard whose lease step is refused does not run
  its append step.
* By reading: [soak.py](../../../scripts/soak.py)'s resume expects the `session cleanup incomplete` line without
  `reason=`, which the tool has printed since before this change.

## Reproduce

Linux with FUSE, from a tree of the commit named (baseline `72dcdf81f` has the script's first form; the `natural` mode
is in `5fc5684f0`'s copy, which also runs on the baseline build):

```sh
make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd
EFS_EVIDENCE_PORTS=18700-18799 python3 scripts/evidence/k205/cleanup_starve.py
EFS_EVIDENCE_PORTS=18700-18799 python3 scripts/evidence/k205/cleanup_starve.py natural 20
EFS_EVIDENCE_PORTS=18700-18799 python3 tests/test_k42_peer_stop_open.py
EFS_EVIDENCE_PORTS=18700-18799 python3 tests/test_k129_dead_appender.py
EFS_SAN_ONLY='revoke_parallel session_latch' bash tests/sanitizer_check.sh tsan
EFS_SAN_ONLY=revoke_parallel bash tests/sanitizer_check.sh asan
python3 scripts/evidence/k205/cleanup_mutants.py
make test
```

The script removes its cluster tree when it finishes and prints where it kept it otherwise. Binaries (SHA-256):
baseline `efs-mgmt` `ed4d10ddd3e59399…`, `efs-fuse` `d1c6d66e1242793e…`,
`tests/faults/efsd` `be4f4b4b9c7c1313…`; fix `43f0bf7eda00a775…`, `755585b50bc39c68…`, `24f7ef5bbf88739e…`.

Raw logs outside Git, `/Users/mike/efs-artifacts/k205-20261129/starve/`, SHA-256:

* `before-72dcdf81f.log` `39202caf419de070b52f82ef80c59ec51cd69ea460ae31ebbe7d83235f17806c`
* `starve-after.log` `ed03957eb95e674a235017c251e09a3b12c7655e44dd5f915fe8c9494ee5882f`
* `natural-before.log` `dfa0d72c71c9f6212b43d43eb106f74b8b506435fa513d9376127b7a3914e882`
* `natural-after.log` `c317885bf8362bad8684a4d1dbd4cd2093ca457e8e23ef5f7020fdbc1b2eb4ce`
* `live-existing.log` `9ab147be4465ad4521e704d89d2960c842b61a43ce865600b77468e0ce7b2ba1`
* `san.log` `cea9fb704b3aed453a14c688f7880d49eff9e745d2f2fe1fb3838e8f3baa22b8`
