# K283: metadata calls behind an unresolved publication (December 11)

Verdict: red-before PASS, fix PASS on an idle-to-moderately-loaded host; gates below. Stops at VERIFY. Not merged.
Branch `claude/elegant-tesla-4ee1e7` from devel `168d066d0`. Row: [K283](../k/K283.md); follows the
[K280 same-size page](k280-same-size-truncate-20261209.md).

## In POSIX terms

A file has publications that are committed but not yet retired, and each Raft commit is slow (150 ms injected). A mount
that holds the file's cache rights then calls `ftruncate()` (growing), `chmod()` or `utimens()`.

| Call | POSIX expects | devel | With the fix |
| --- | --- | --- | --- |
| `ftruncate(fd, size + 4096)` | 0 | -1 `EIO` after 8.00 s, 344 RESOLVE entries | 0 after 6.39 s, 38 entries |
| `chmod(path, 0600)` | 0 | -1 `EIO` after 30.00 s, 470 entries | 0 after 6.33 s, 38 entries |
| `utimens(path)` | 0 | -1 `EIO` (K280 page: 30.05 s, 440 entries) | 0 after 6.40 s, 38 entries |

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

A SURRENDER reaches the handler as a forwarded submit, and such a thread refuses to forward a proposal. The helper
clears `host_serving_forward` around its own submit: without that, the batch for a group this member does not lead is
refused and the drive is serial again. The per-shard loop already forwards from the same thread (`host_bg_propose`).

Checked by reading: `apply_txn_batch_cmd` goes on past a refused command (it stops only on `UNSUPPORTED`, `IO`,
`NOMEM`, `TXN_FULL`, `TXN_VALUE`, which then reach the fallback). A forwarded entry that was refused or got no answer
has no ref, and the failed flush sends the caller to the loop.

## Tests

- `tests/test_fin_abort_handoff.py` (in `make test`), real functions, 64 participants over two groups: one drive and the
  finisher propose 2 entries and no per-shard command; inside a forwarded submit the same; a refusal inside the batch,
  an unanswered forward and a failed wait fall back to all 64, with `miss` as before and no RETIRE after a refusal;
  one participant is sent as before. Four mutants killed: no batch, wait verdict ignored, forward flag kept, finisher
  serial.
- `tests/test_txn_decision_sweep.py` stubs the batch as failed, so its K209 cases still test the per-shard loop.
- Candidate live group K283: the three calls above must return 0 with at most 64 entries (`K280_MAX_ENTRIES`).

The 38 entries of a green run are 19 pinned publications, two entries (one per group) each, all
`truncate-pin-finish ... rc=0`, no fallback.

## Limits

- The time left still grows with the number of pinned publications: 19 × 2 × 150 ms = 5.7 s of the 8 s that
  `ftruncate()` has. A slower commit, or more pins, can still end in `EIO`.
- A member that holds a retired replica of a group (after a membership change) gets no local verdict for the batch and
  falls back to the serial loop: as slow as before for that group. By reading, not run.
- When a group gives no answer, a drive now waits for the batch and then for the loop's first shard of that group.
- The fault hook sees only drives inside a client call; the sweeper's and finisher's entry counts come from the unit
  test only.
- Not measured: real slow disks, 6 or 9 members, RDMA, the K280 page's untraced `write()`/`fsync()` `EIO` under load.

## Environment and reproduction

amd (32 CPUs, shared, load 8 to 12), three loopback members, TCP, buffered I/O, system libfuse 3.18.2
(`EFS_FUSE_PREFIX=`), stores `/data1/efs/runs/k283-20261211/store` (`EFS_STORE_ROOT`), 1 GiB quota, 128 MiB file.
fcstor005 and fcstor006/008-012 did not answer ssh, so nothing ran there.

```bash
make -j16 EFS_FUSE_PREFIX= efsd efs-fuse efs-mgmt tests/faults/efsd
EFS_STORE_ROOT=<dir> K280_SIZE_MIB=128 K280_DELAY_MS=150 python3 tests/test_k280_same_size_truncate.py --probe --only=grow   # or chmod, utimens
python3 tests/test_fin_abort_handoff.py
```

The probe is report-only; run it on `168d066d0` for the red column. Drop `--probe` and add `K280_MAX_ENTRIES=64` for the
assertion.

## Gates

GATES
