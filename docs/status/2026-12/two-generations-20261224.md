# One `write()` and `fsync()` can leave two sets of fragment files (Dec 24)

**Verdict: no wrong or lost bytes, no lost space; as built. Not a release blocker. Judged: 8 files with two sets, all right.** `fsync()` uploads a chunk a
second time when another upload of it is still in flight; the set the metadata does not name is deleted within
seconds. It is in 1.0.

## Which set is named, and is it whole

Plain devel `b8f7bd263177`, three members on one host, 120 files of one 128 KiB chunk, different bytes each, one
`write()`, `fsync()`, `close()`. Two files left two sets (6 files: three slots each, every payload right). For each:

- The metadata names one set: with it moved aside a fresh mount's `read()` is `EIO`, with the other moved aside it is
  exact. The named set has all three slots and the right bytes.
- `read()` from a fresh mount is exact with every member up and with each of the three stopped in turn.
- `efs-mgmt status`: `Degraded chunks: 0`. No degraded-acknowledgement or `why=` line; the mount's unmount summary is
  all zeros.

No run of this probe saw a set with fewer than three slots, named or not. A five-file listing seen earlier in a test
run (one set with slots 1 and 2 only) is taken to be the other set, half removed or half written; that is an inference
from the runs here: after unmount every generation had three slots, and every one of the 31 writer mounts whose log is
kept ends with `degraded acknowledgements at unmount` all zeros.

## Five more, read with a member down while both sets were there

Same base and host, `probe_member_down.py`, 2,242 more files (three clusters). The probe hard-links every fragment file
as soon as `fsync()` returns 0. The server removes the superseded set within 0.1 to 3 s, so before each read the probe
puts it back from those links: "both there" below is that recreated state, in the probe's own store.

| File | Named set at `fsync()` return | Other set at `fsync()` return | Left by the server itself |
|---|---|---|---|
| f8, f177, f299, f540, f15 (one per cluster run) | 3 of 3 slots, all members | 3 of 3 slots, all members | the named set, whole |
| f1123 | 3 of 3 slots | 1 slot, gone before it could be linked | the named set, whole |

For the five with both sets: with no member down and with each member down in turn, from a fresh mount, `read()` was
exact with both sets there and with the other set moved aside, and `EIO` with the named set moved aside (60 reads: 40
exact, 20 `EIO`). So a degraded read did not build from the other set. Both sets hold the same bytes: the content alone
cannot tell them apart, only the moved-aside reads do. f1123's partial set was already being removed (two slots gone at
the first look, the third 0.1 s later).

`fsync()`'s flush takes its own second snapshot of the chunk and uploads it under a new ticket while the write-back
thread's upload of the first is in flight: two snapshots, not a resend.

## Where the other set comes from

Two uploads of one write, not a resend after a give-up and not a repair. The client's trace for such a file
(`EFS_DCACHE_TRACE=1`): `snap-copy` (the write-back thread takes the full chunk and uploads it), `own-copy`,
`snap-copy`, then one `put-record`, for the second upload. `own-copy` is `dcache_flush_ci` under
[K171](../k/K171.md) rule B (`src/client/write.c`, "copy it rather than wait behind a rewriter's uploads"; commit
`639b78c55a`, Dec 7): `fsync()` and `close()` do not wait for an upload already in flight, they send their own copy.
The first upload then finds a newer one and is dropped without a record. **No log names its ticket or generation.**

## Whether it goes away

Yes. In one file it was gone 0.4 s after `fsync()` returned, in the other within 37 s (the first look after); 90 s
after that, mounted and idle, and 90 s after a clean unmount, nothing had changed: 360 fragment files, 120
generations of three. By source the abandoned upload is collected by the orphan pass, every `GC_LOOP_MS` = 1 s
(`src/server/raft_host.c`); which pass took these files was not traced. So the C1b tests wait for one set of three.

## 1.0

Same probe, 60 files a run, ten runs each of 1.0 (`d6c2a095ec2a`) and devel, alternating, fstor007:

| | files with two sets | runs that had one | left after unmount | read back |
|---|---|---|---|---|
| 1.0 | 2 of 600 | 1 of 10 | 3 slots every time | 600 of 600 equal |
| devel | 8 of 600 | 7 of 10 | 3 slots every time | 600 of 600 equal |

A first devel series left 4 of 600 (the 1.0 arm of that series did not start: its fault build was missing). Rule B is
in 1.0. Whether devel does it more often than 1.0, and why, is not settled by these counts.

## Reproduce

In a built tree (`make all tests/faults/efsd`) on a data volume:

```bash
EFS_DCACHE_TRACE=1 python3 scripts/evidence/two-generations/probe.py 120 2
python3 scripts/evidence/two-generations/probe.py 60 0
EFS_DCACHE_TRACE=1 python3 scripts/evidence/two-generations/probe_member_down.py 1100 4
```

ORCD fstor007, private libfuse 3.18.3, TCP over loopback; the host was shared. Kept, nothing removed:
`/data1/efs/runs/twogen-a5dcbd9c/` (stores and logs of every run), the logs `probe3-devel.log` and `alt-*.log` in the
two trees (the second series overwrote the first devel series' `alt-*.log`; its counts are in
`alt-a5dcbd9c.results.first`), `alt-a5dcbd9c.results` under `~/orcd/scratch/efs`.

## K row

[K540](../k/K540.md), 1.2: a speed item (the second upload's traffic). This page is its evidence.
