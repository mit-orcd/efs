# K283: metadata calls behind an unresolved publication (December 11)

Verdict: red-before PASS, fix PASS on an idle-to-moderately-loaded host; gates below. Stops at VERIFY. Not merged.
Branch `claude/elegant-tesla-4ee1e7` from devel `168d066d0`, devel `7f5ef1531` merged in. Row: [K283](../k/K283.md); follows the
[K280 same-size page](k280-same-size-truncate-20261209.md).

## In POSIX terms

A file has publications that are committed but not yet retired, and each Raft commit is slow (150 ms injected). A mount
that holds the file's cache rights then calls `ftruncate()` (growing), `chmod()` or `utimens()`.

| Call | POSIX expects | devel | With the fix |
| --- | --- | --- | --- |
| `ftruncate(fd, size + 4096)` | 0 | -1 `EIO` after 8.00 s, 344 RESOLVE entries | 0 after 6.40 s, 38 entries |
| `chmod(path, 0600)` | 0 | -1 `EIO` after 30.00 s, 470 entries | 0 after 6.36 s, 38 entries |
| `utimens(path)` | 0 | -1 `EIO` after 30.00 s, 516 entries | 0 after 6.47 s, 38 entries |

On-disk effect: none beyond what a successful call writes. The same RESOLVE and RETIRE commands are applied; they
travel in fewer Raft entries.

## Cause and change

The member refuses the mount's SURRENDER until it has finished the file's decided publications, and it sent their
RESOLVEs one Raft entry per participant shard, waiting for each (64 commits per publication).

`host_resolve_batch` (`src/server/raft_host.c`) sends them as the first attempt already does (K29): one `TXN_BATCH`
entry per group and one `host_wait_refs`. `host_resolve_shards` (SURRENDER/GRANT_ACK pin finish, shrink, sweeper,
recovery) and `host_fin_one` (finisher) call it first. On anything but all-OK they run the per-shard loop as before, so
K209's accounting is unchanged. RETIRE is still proposed only after every RESOLVE answered OK. No new thread, timer,
bound, deadline, wire or log format. No single-flight gate.

### The forward flag (tech lead's ruling, December 11: yes, on conditions)

A thread serving a command another member forwarded (`host_serving_forward`) refuses to forward a proposal, so that
forwards cannot chain. The mount sends SURRENDER to the leader itself; it arrives marked only when a member forwarded
it because leadership moved between that member's role check and its propose. The member serving it then drives the
pins with the flag set, and the batch for a group it does not lead would be refused. The helper saves the flag, clears
it around its own submit and restores the saved value. This is the one hop `host_bg_propose` (the per-shard loop)
already makes from the same thread.

It stays one hop: the sender marks the batch `HOST_SUBMIT_FORWARDED` (`host_rpc_submit`, `host_submit_self`); the
receiver sets the flag from that mark (`server_raft_host_submit`, `host_submit_serves_forward`), answers NOT_PRIMARY if
it does not lead the group ("A forwarded command is answered here only by the leader"), and `host_propose_impl` would
refuse a further forward (`host_forward_refused`). Any answer but all-OK, NOT_PRIMARY included, goes to the per-shard
loop.

| Check, amd, three members | Result |
| --- | --- |
| Marked `TXN_BATCH` of RESOLVEs sent to a follower of its group (`scripts/evidence/k283/one_hop.py`) | rc -15 (NOT_PRIMARY), names the leader, appends nothing; the leader applies the same bytes (rc 0) |
| Growing `ftruncate()`, every delegation command forced to the forwarded state (scratch patch below), drive on a member that does not lead group 2 | with the clear: 0 after 6.43 s, 38 entries (2 per pin finish) |
| The same without the clear | -1 `EIO` after 8.00 s, 348 entries |
| `--relay`: inode group's leader moved to member 3 just before the call | 0 after 6.43 s, all 38 entries on member 3 (the mount found the new leader itself, so this did not produce a forwarded SURRENDER) |

Scratch patch, never committed: after `clen = plen - 1;` in `server_raft_host_submit`, add
`if (clen >= 2 && cmd[0] == EFS_MD_CMD_SESSION && cmd[1] == EFS_MD_SESS_DELEGATE) host_serving_forward = 1;`.
The real path (a leader change in that window) was not produced.

Checked by reading: `apply_txn_batch_cmd` goes on past a refused command (it stops only on `UNSUPPORTED`, `IO`,
`NOMEM`, `TXN_FULL`, `TXN_VALUE`, which then reach the fallback). A forwarded entry that was refused or got no answer
has no ref, and the failed flush sends the caller to the loop. A forwarded entry **answered OK does count**: the
leader's submit reply is the entry's apply verdict, the first non-OK of its commands, so OK means every RESOLVE in it
applied (the green runs depend on this: the drive runs on one leader, the other group is led elsewhere).

## Tests

- `tests/test_fin_abort_handoff.py` (in `make test`), real functions, 64 participants over two groups: one drive and the
  finisher propose 2 entries and no per-shard command; inside a forwarded submit the same; a refusal inside the batch,
  an unanswered forward and a failed wait fall back to all 64, with `miss` as before and no RETIRE after a refusal;
  one participant is sent as before. Four mutants killed: no batch, wait verdict ignored, forward flag kept, finisher
  serial.
- `tests/test_txn_decision_sweep.py` stubs the batch as failed, so its K209 cases still test the per-shard loop.
- Candidate live group K283: the three calls above must return 0 with at most 64 entries (`K280_MAX_ENTRIES`).

The 38 entries of a green run are 19 pin finishes (`truncate-pin-finish ... rc=0`), two entries (one per group) each;
a fallback would have added held entries.

## Limits

- The time left still grows with the number of pinned publications: 19 × 2 × 150 ms = 5.7 s of the 8 s that
  `ftruncate()` has. A slower commit, or more pins, can still end in `EIO`. On `bdd1f3a15`, growing `ftruncate()`
  returned 0 in 13 of 13 runs: 6.38 to 6.43 s alone (5), 6.53 to 7.12 s with four copies at once (8).
- A member that holds a retired replica of a group (after a membership change) gets no local verdict for the batch and
  falls back to the serial loop: as slow as before for that group. By reading, not run.
- When a group gives no answer, a drive now waits for the batch and then for the loop's first shard of that group.
- The fault hook sees only drives inside a client call. For the others, a scratch build of `bdd1f3a15` with one trace
  line at the end of `host_resolve_batch` and one in `host_fin_one` (never committed): the sweeper's drives (`stop=0`)
  beside a `grow` probe were 8 of 8 batched, 2 entries, rc 0; `test_k211_pack_apply_race` had 20 of 20 finisher drives
  batched. `test_k148_dead_coordinator` produced no re-drive: recovery's call is covered by reading only.
- Not checked: sanitizers, a leader change during the batch wait, a restart between RESOLVE and RETIRE, real slow disks,
  6 or 9 members, RDMA, the K280 page's untraced `write()`/`fsync()` `EIO` under load.

## Environment and reproduction

Tested source: red on devel `168d066d0`; first green on `202caef3a` (later commits there change only a comment in
`src/`); repeats, one-hop check and `make test` on the merged head `bdd1f3a15`. Trees copied with `git archive` and
built there with `tests/faults/efsd` (no build id).
amd (32 CPUs, shared, load 8 to 12), three loopback members, TCP, buffered I/O, system libfuse 3.18.2
(`EFS_FUSE_PREFIX=`), stores `/data1/efs/runs/k283-20261211/store` (`EFS_STORE_ROOT`), 1 GiB quota, 128 MiB file.
fcstor005 and fcstor006/008-012 did not answer ssh, so nothing ran there.

```bash
make -j16 EFS_FUSE_PREFIX= efsd efs-fuse efs-mgmt tests/faults/efsd
EFS_STORE_ROOT=<dir> K280_SIZE_MIB=128 K280_DELAY_MS=150 python3 tests/test_k280_same_size_truncate.py --probe --only=grow   # or chmod, utimens
python3 tests/test_fin_abort_handoff.py
```

The probe is report-only; run it on `168d066d0` for the red column. Drop `--probe` and add `K280_MAX_ENTRIES=64` for the
assertion. Cleanup: the test stops its own daemons and mounts; delete `<dir>`.

## Gates

| Check | Result |
| --- | --- |
| `make -i test`, amd, `EFS_FUSE_PREFIX=`, merged head `bdd1f3a15` | PASS against devel: the same four `Error 1` lines as devel `168d066d0` (Makefile:675 `test_build_libfuse` prefix, :874 `k33_daemons` pid, :925 `test_tmpdir_hygiene`, :953 qualify plan). Devel `7f5ef1531` itself was not run. An earlier head had a fifth, `test_k168_hint_writers` (new local hint not counted), fixed |
| K283 group commands (grow, chmod, utimens), `one_hop.py`, `test_k152_double_stale` (log order holds), `test_k204_pin_finish`, merged head | PASS |
| `test_k280_same_size_truncate`, `test_k148_dead_coordinator`, `test_k148_peer_silent`, `test_k209_late_prepare`, `test_k211_pack_apply_race`, `202caef3a` | PASS |
| `test_k208_shrink_beside_fsync` | FAIL on both: "0 stale rounds, the cell tested nothing", 3 of 3 on devel `168d066d0` and 3 of 3 on `202caef3a` |
| Mac: slicer tests of the touched functions, `gen_settings --check`, env inventory, sanitizer scheduler, `make docs-check` | PASS (`test_k32_entry_count`, `test_mkdir_admission_apply`, `test_txn_decision_sweep`, `test_dir_migrate_visibility` need `libefs.a`: run on amd, PASS) |
| Sanitizers | NOTRUN |
