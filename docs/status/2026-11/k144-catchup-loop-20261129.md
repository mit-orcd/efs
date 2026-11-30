# K144: loop of the E3 catch-up test under load after the Nov 29 sighting (Nov 29 2026)

Purpose: reproduce [K144](../k/K144.md) (blocks alpha) again and capture the first wrong read. Facts only, no fix, no
product change. Earlier attempt: [Nov 20](k144-returning-read-20261120.md).

Verdict: **NOT REPRODUCED**: 0 wrong reads in 2,095 rounds (419 runs) on two trees, among them 419 `SIGTERM`
restarts of member 1 in round 2, the shape of the sighting. **The loop wrote at about a sixth of the failing run's
rate** (below), so it did not recreate that load. Which read path answered, what the read gate saw, the member's applied index
against the commit index at the read, and whose bytes were returned: **NOTRUN** (no wrong read to examine).

## The sighting, in POSIX terms

From the gate log on `587e15d2c` (`fcstor007`, 8-job gate;
`~/efs-artifacts/gate-budget-release-20261129/dev/gate-3/fail-853.log`, sha256
`24c9e15427bef25eff0c3a8ad4376de5df61a8978237e485c8e037fb7b12b412`):

- Call: open and `read()` of a whole acknowledged file (`r2/w2-00000`, 47,831 bytes) through a new mount on member 1,
  0.46 s after that member logged `raft-host: up` again after a `SIGTERM` restart (4 members, round 2).
- Returned: success, 47,831 bytes, different from the written bytes from offset 0, not zeros there. No errno.
- Expected: the written bytes. A wait, or an error such as `EIO`, `EAGAIN` or `ETIMEDOUT`, would also keep the
  invariant.
- A second read of the file, made right afterwards, returned the right bytes (`again=None`).
- The file existed before the stop (by reading of the harness): the probe reads the ten newest acknowledged names and
  the first five, `r2/w2-00000` is the first file of writer 2, and the member is stopped only after five files are
  acknowledged. So this was wrong bytes for a file acknowledged before the restart, not for one written while the
  member was down.
- Raft indices, sampled **after** the wrong read: member 1, group 0, applied 17,417 and commit 17,417; the leader's
  commit 17,449. Member 1 hosts group 0 only.

The log does not hold the returned bytes, and the stores were deleted.

## Series

[`loop.sh`](../../../scripts/evidence/k144/loop.sh): five loops of
[`e3_capture.py`](../../../scripts/evidence/k144/e3_capture.py) `4` (that is, `tests/test_e3_catchup.py 4`, five rounds
per run) beside one loop each of the six tests that ran during the failing gate's window (`test_k185_read_truncate`,
`test_stop_blocked_stderr`, `test_pump_logging`, `test_d4_progress`, `test_k33_bookkeeping`, `test_w159_apply_wait`).
The first wrong read would stop all loops and keep that run's stores and logs.

A restart of member 1 (the member outside group 2, the shape that failed) happens in round 2 (`SIGTERM`) of every run,
and in some round-5 `SIGKILL` restarts.

| series | tree | runs, rc 0 | rounds | restarts of member 1 (`SIGTERM` / `SIGKILL`) | wrong reads | neighbour runs, rc 0 |
|---|---|---|---|---|---|---|
| 1 | devel `0908af396` | 201 of 201 | 1,005 | 201 / 62 | 0 | 546 of 546 |
| 2 | `587e15d2c`, the tree that failed | 218 of 218 | 1,090 | 218 / 88 | 0 | 604 of 604 |

- Series 1 ran 69 minutes (18:47 to 19:56 EST) and was stopped by hand with the stop file; runs in flight finished.
  A run took 86 to 133 s. 469,156 files were acknowledged; no probe read was counted bad.
- Series 2 ran 77 minutes (19:57 to 21:14 EST) until its time limit. A run took 88 to 151 s. 508,998 files were
  acknowledged; no probe read was counted bad.
- Both trees: `tests/test_e3_catchup.py` and `tests/k33_daemons.py` are the same. Product code differs: from
  `587e15d2c` to `0908af396` come the K205 forward and RDMA cut changes, a batch of efficiency changes (one makes the
  retirement of queued ReadIndex requests linear, `22648521b`) and the K206 client fix. So series 1 alone says little
  about the failing tree.
- Capture check: with `K144_FORCE=1` one byte of the first compared read is flipped; the run then failed and wrote the
  bytes and the JSON (stat on each mount, second read, other mounts, `raft-status` of every member, differing ranges).

## Write rate against the failing run

Files acknowledged per round (`acked`, and `acked_while_down` while the victim was stopped), from the round lines:

| run | rounds counted | `acked` median (min to max) | `acked_while_down` median (min to max) | catch-up, s, median |
|---|---|---|---|---|
| failing gate, round 1 (round 2 printed no line) | 1 | 2,442 | 1,481 | 0.28 |
| series 1, all rounds | 1,005 | 428 (174 to 1,250) | 239 (65 to 1,072) | 0.43 |
| series 1, round 2 | 201 | 401 (205 to 1,140) | 224 (107 to 948) | 0.40 |
| series 2, all rounds | 1,090 | 411 (180 to 2,627) | 233 (57 to 1,691) | 0.43 |
| series 2, round 2 | 218 | 386 (233 to 1,530) | 222 (105 to 997) | 0.40 |

3 of 2,095 rounds reached 2,000 acknowledged files. So the returning member usually had far less to catch up on, with
far fewer writes arriving, than in the one failing run seen. The probe made 35,100 reads in all (every one right, none
transient), 6,945 of them after a round-2 restart of member 1.

## Environment and reproduction

- `fcstor010` (24 cores, gcc 11.5.0, Python 3.9.25, private copy of libfuse), not the gate's `fcstor007` (96 CPUs).
  Load average about 35 to 48. Every loop in its own user, network, mount and pid namespace, TCP on loopback, buffered
  I/O, the harness's store quota, stores under `/tmp` (`/dev/md0`).
- The [K207 series](k207-late-flush-20261129.md) and two builds ran on the host during part of series 1 (about 18:59 to
  19:10), and one build during its later part.
- Builds: base `6ede10a1e` plus the diff to the commit, blob hashes of `src`, `include`, `tests` and `Makefile`
  checked, `make all test-bins tests/faults/efsd`, exit 0, 10 warnings.

| binary | `0908af396` | `587e15d2c` |
|---|---|---|
| `efsd` | `809d219e5a662681025eb7a869eea3a4fc803c230e99c8cc63cd215609292c92` | `f6456ce49ef7014fb47494d7811a582361af9975bc590812cf712ceb3080f54e` |
| `efs-fuse` | `e478a36463f28010f9f17ccca57bbcfb2a29b22619ecfffbb7896bb343408b67` | `337196e66fe01aaa4386a93babca0f38e063c560833fd603e908e2a92b798e6b` |
| `efs-mgmt` | `053189e71b68da0a015ee44db1a771f3cb3964c89804e39476985224f6876e59` | `816d34bca2684f307929d1d83f5e52064377f40f8d9779eb680955e00a4a521b` |
| `tests/faults/efsd` | `2f3a1384cfee1527017855ae9edfbd9e2ebe9487cf516b8162c812b1e6b4e752` | `c85cf378f2e207241d5f13ef4affd58a830d3c84a62e85e35a1c8aefbe77d982` |

From the root of a built tree (for series 2, copy the two scripts into the `587e15d2c` tree):

```bash
make -j8 all test-bins tests/faults/efsd tests/faults/mapttl-client
sh scripts/evidence/k144/loop.sh /tmp/k144-out /tmp/k144-run 5 4500
```

`runs.tsv` in the output directory holds one line per run; a hit leaves `stop` and `hit-*.tar.gz`. Delete the run
directory afterwards.

Logs: `fcstor010:~/efs-artifacts/k144-20261129b/` (`series1/`, `series2/`, `series*.summary`, `sum.py`,
`SHA256SUMS`, sha256 `06f03c61553bb235de86ed2a957968e11deaf731beede4e23f9f62fc338f4746`).

## Limits

- The host, its CPU count and the load differ from the failing gate, which ran 8 jobs on 96 CPUs. Eleven concurrent
  tests on 24 cores slowed the E3 test itself; a lighter loop (one or two E3 loops beside the neighbours, checked to
  reach about 2,000 files per round) was not run.
- The one sighting gives no rate. 0 wrong reads here does not show the defect is gone on either tree.
- No tracing or status sampling ran beside the test, so member 1's applied and commit indices at the probe reads of
  these runs are not known; only the file counts and catch-up times above.
- A second series with the member's read-path tracing was not run: without a hit rate it would only change the timing.
