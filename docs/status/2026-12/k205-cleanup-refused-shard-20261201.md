# K205 follow-up: one refused cleanup shard of a session revoke (Dec 1)

[K205](../k/K205.md), [K129](../k/K129.md), [K42](../k/K042.md). Correction to one paragraph of the
[append page](k205-append-once-20261201.md).

**Verdict: PASS for the forced order (devel fails it, the fix passes), for 20 rounds beside a live appender, for the
mutants, for the sanitizer entries of the touched files and for every command of the unit run on the merged tree (a
first run stopped at a [K171](../k/K171.md) test that fails on devel too); gate hosts, `make test-all` and a revoke with
many refused shards NOTRUN.**

Commits to reproduce from, on devel `fcd3fe178`: baseline `021509c2e` (devel plus a test-only hold that can name one
shard, and the script's first form), fix `5af0121c3`, then `dcad6558d` (this page, the runbook, and one product line:
the client's new `efs: session cleanup refused` line prints the revoke's old epoch, `res.old_epoch`, where `5af0121c3`
prints the mount's own session epoch; the two differ only if another coordinator fenced in between).

The live runs used the same changes before two rebases, on devel `59783a5de`: `72dcdf81f` (baseline) and `5fc5684f0`
(fix). The earlier unit run and the sanitizer entries used `408d88fbf` (on devel `e7c7a374f`), which differs from
`dcad6558d` in documents and evidence scripts only. Devel's changes between `59783a5de` and `e7c7a374f` include K217's
client write path (`src/client/write.c`), which the live runs did not have.

`15859c252` merges devel `14e68cbd0` into `142630b4c` (`dcad6558d` plus a documents commit). Of the files under `src`,
devel changed `raft_host.c` and `peer_pool.c`, not `session_revoke.c`, its header or its harnesses. On `15859c252` the
unit run below ran; the live runs and the sanitizer entries did not.

## What failed, in POSIX terms

Mount A has appended to files F1 and F2 and is killed with data it never published. The operator runs
`efs-mgmt raft-session <member> fence <A>` to release it. The files' inodes are on different metadata shards. If the
server keeps refusing the cleanup of F1's shard for 20 s:

| | devel | fix |
| --- | --- | --- |
| `fence` | exit 1 after 20.1 s, names F1's shard only | the same, and one `session cleanup refused` line per further shard left (the first is the stop line's) |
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
  That failure is then the one reported. Every other shard left without a finished step (never taken, or stopped at by
  another worker) is listed in one `session cleanup unfinished` line (follow-up, below).
  This includes a shard whose budget ends, after a certified wait, on a request with no answer or on an uncertified
  `BUSY`: the step may have applied. Review found that the first version of the fix (up to `9a222baf4`) counted both
  as a refusal and printed the shard as refused.
* The fence stage still stops at its first failure, so `FINISH` never follows a partial fence.
* No wait is longer and no timer is new. After one refusal has used its 20 s, a step that begins later is tried once:
  its certified refusal is its answer. A step already waiting keeps its 20 s.
* The revoke still fails (exit 1, the same `session cleanup incomplete` line). It adds
  `session cleanup refused: epoch=<E> shard=<S>` per shard left after the first, which the stop line names (`efs: ...`
  and `refused=<n>` from a mount's unmount; the follow-up below adds the uuid).
  A lease-phase refusal skips that shard's append phase (by reading).

## Follow-up after the review (branch `claude/k205-followups`)

* **No answer after a certified wait.** When the budget of a step ends with no answer after a certified wait, the stage
  stops as before, but the `session cleanup incomplete` line now prints `reason=outcome-unknown waited=<the wait's
  reason>` instead of the wait's reason as if nothing had changed (it printed `reason=append-open-by-other-session`
  there). An uncertified `BUSY` names itself (`uncertified-busy`). The first words of the line are unchanged. The
  unmount line carries the same two fields.
* **Shards left.** One line `session cleanup unfinished: uuid=<U> epoch=<E> shards=<n> list=<s,s,...>; resume each
  with cleanup-leases and cleanup-appends <uuid> <epoch> <shard>` names every touched shard whose step did not finish
  and is neither the stop line's shard nor a refused one (`efs: ` prefix and `unfinished=<n>` from a mount). A shard
  the probe proved empty or that was cleaned is not listed. A second worker that stopped at another shard in the same
  stage is listed too, since that shard is not clean.
* **The refused lines carry the uuid**, and the first refused shard, which the stop line already names, is not printed a
  second time.
* **A BUSY that stops the stage is no certificate:** its reply salt is never printed as the reason, so an uncertified
  `BUSY` after a certified wait reads `uncertified-busy` (not `outcome-unknown`: nothing says whether the step applied
  or what the wait was), and only a stop with no answer after a certified wait reads `outcome-unknown waited=<reason>`.
* The lines are written under the stream's lock, so a mount's other threads cannot split one.
* Checks, on `intel1` (x86-64, gcc 14.3.1) for the code and the unit scripts, on the Mac for the mutants script:
  `test_session_revoke_parallel.py` (the unfinished set, the reason and the printed lines, with a stub that
  gives an uncertified `BUSY` no certified salt), `test_session_fence_finish.py` mode 4, `test_k114_read_sites.py` and
  the mutants script: 19 of 19 refused (13 before, six new; Mac).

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
  every shard refused, a stopping failure after a refusal, an uncertified `BUSY`, a budget that ends on no answer or
  on an uncertified `BUSY` after a certified wait (two such shards: the first stops the stage), one and 16 workers.
  `test_session_cleanup_cli.py`: the try-once rule.
* [cleanup_mutants.py](../../../scripts/evidence/k205/cleanup_mutants.py): 13 of 13 mutants refused (Mac). The live runs and the unit
  run below are older than the review fix.
* Sanitizer entries on `intel1`, `tests/sanitizer_check.sh` with `EFS_SAN_ONLY`: ThreadSanitizer `session_latch` and
  `revoke_parallel` PASS; AddressSanitizer with UBSan `revoke_parallel` PASS (`session_latch` has no entry there).
  Run by hand: `test_session_cleanup_cli.py`'s client half PASS with AddressSanitizer and UBSan; its server half is
  refused on devel too, by AddressSanitizer (stack use after return, `server.c:108`) and by UBSan (`server.c:47`, null
  member address).
* Unit run of `15859c252` on VM `efs1` (aarch64, gcc 15.2.1), temp files under the home directory (the fault harness
  refuses `/data1`): `make` rc 0. `make test` rc 2 after 393 s at `test_k171_unit_gate.py`, an assertion in
  `departure_moves`. [unit_gate_loop.py](../../../scripts/evidence/k205/unit_gate_loop.py), 500 runs of that test's
  binary: devel `14e68cbd0` failed 2 with the same assertion, the merged tree 1. Then `make -i test`: rc 0 in 450 s, no
  command failed or was ignored, 15 lines name `NOTRUN`. `efsd` `3f79f84844e26b1c…`, `efs-fuse` `8201a53f3931e7f2…`,
  `efs-mgmt` `6170477d59ba8082…`.
* Earlier unit run, `408d88fbf`: `make -i test` rc 0 in 591 s, 14 `NOTRUN` lines, one command failed
  (`test_txn_stack_frames.py`, `save_desired` 8240 bytes against 8192; [K182](../k/K182.md), fixed on devel since).
  `efsd` `83358d2510c89991…`, `efs-fuse` `120e57663d806ff1…`, `efs-mgmt` `cc30676c2885a9fd…`.

## Correction to the append page

Its paragraph "To be refused only because of `bar_gen`, a step needs another client to set and clear a bar ... and to
leave every other captured row identical" is most likely wrong. By reading `append.c`, every change of a lane's bar
writes or deletes the file's append cursor row in the same transaction, and the two cleanup transactions that compare
lane rows compare that row too, so a bar-only change is not one a real transaction makes. No run forced or showed it.

## Left as found (not changed)

* (Fixed Dec 2, [K233](k233-fence-earlier-epochs-20261202.md): a later fence now cleans every earlier epoch.) A later
  `fence` reported success while rows of an earlier epoch remained (measured above): it cleaned only the epoch it
  had just ended. The header and a code comment said a later fence resumes a failed cleanup; they and the runbook are
  corrected. `test_k42_peer_stop_open.py` round 2 says the operator's fence "completes" the cleanup and asserts only
  its exit status.
* By reading: within one shard, if the release of one file's open reservation is refused, the shard's other files are
  not reached (`efs_meta_append_session_next` takes the first file); a shard whose lease step is refused does not run
  its append step.
* By reading: [soak.py](../../../scripts/soak.py)'s resume expects the `session cleanup incomplete` line without
  `reason=`, which the tool has printed since before this change.
* [test_k171_unit_gate.py](../../../tests/test_k171_unit_gate.py) fails now and then, on devel too (counts above). By
  reading, its check after `finish()` can be satisfied by the wake the preceding `advance()` caused, before the closer
  has seen the departure. Not fixed here (K171's test).

## Reproduce

Linux with FUSE, from a tree of the commit named (the baseline has the script's first form; the `natural` mode is in the
fix's copy, which also runs on the baseline build):

```sh
make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd
EFS_EVIDENCE_PORTS=18700-18799 python3 scripts/evidence/k205/cleanup_starve.py
EFS_EVIDENCE_PORTS=18700-18799 python3 scripts/evidence/k205/cleanup_starve.py natural 20
EFS_EVIDENCE_PORTS=18700-18799 python3 tests/test_k42_peer_stop_open.py
EFS_EVIDENCE_PORTS=18700-18799 python3 tests/test_k129_dead_appender.py
EFS_SAN_ONLY='revoke_parallel session_latch' bash tests/sanitizer_check.sh tsan
EFS_SAN_ONLY=revoke_parallel bash tests/sanitizer_check.sh asan
python3 scripts/evidence/k205/cleanup_mutants.py
make -i test    # then look for "(ignored)" lines
python3 scripts/evidence/k205/unit_gate_loop.py . 500 /tmp/k205-unit-gate
```

The script removes its cluster tree when it finishes and prints where it kept it otherwise. Binaries (SHA-256):
baseline `efs-mgmt` `ed4d10ddd3e59399…`, `efs-fuse` `d1c6d66e1242793e…`,
`tests/faults/efsd` `be4f4b4b9c7c1313…`; fix `43f0bf7eda00a775…`, `755585b50bc39c68…`, `24f7ef5bbf88739e…`.

Raw logs outside Git, `/Users/mike/efs-artifacts/k205-20261129/starve/` (`SHA256SUMS` there lists all), SHA-256:

* `before-72dcdf81f.log` `39202caf419de070b52f82ef80c59ec51cd69ea460ae31ebbe7d83235f17806c`
* `starve-after.log` `ed03957eb95e674a235017c251e09a3b12c7655e44dd5f915fe8c9494ee5882f`
* `natural-before.log` `dfa0d72c71c9f6212b43d43eb106f74b8b506435fa513d9376127b7a3914e882`
* `natural-after.log` `c317885bf8362bad8684a4d1dbd4cd2093ca457e8e23ef5f7020fdbc1b2eb4ce`
* `live-existing.log` `9ab147be4465ad4521e704d89d2960c842b61a43ce865600b77468e0ce7b2ba1`
* `san.log` `cea9fb704b3aed453a14c688f7880d49eff9e745d2f2fe1fb3838e8f3baa22b8`
* `intel1-sanitizer-tsan-408d88fbf.log` `c727439f149cf6633223ef9f51956ac130f3a37610fe069f03b0b65675eb51fb`
* `intel1-sanitizer-asan-408d88fbf.log` `055d3164d28581f1506569c90980d52b89f264ccfc11f2c34cfd8ee2b91a47ff`
* `efs1-maketest-408d88fbf.log` `6732064a5c413f26867aea5ad848db310a5e909f6f00a55854fe3c38874243fa`
* `efs1-maketest-15859c252.log` `104c9bb22673ee7e93f08c4b5f67745351b75d9b5e8f4985f1dea7e1a81dc94c`
* `efs1-maketest-i-15859c252.log` `6a15b5f379460dd1016943775a87cd6fef18e5e7c186a32d4aa8e3f53616c4a6`
* `efs1-unit-gate-loop.txt` `ae43f07c2efb82ec32e3fa91e5b1552c6ec33fc6aafb9fe680bcb90e04eedc31`
