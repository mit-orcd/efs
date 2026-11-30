# K144: loop of the E3 catch-up test under load after the Nov 29 sighting (Nov 29 2026)

Purpose: reproduce [K144](../k/K144.md) (blocks alpha) again and capture the first wrong read. Facts only, no fix, no
product change. Earlier attempt: [Nov 20](k144-returning-read-20261120.md).

Verdict: **NOT REPRODUCED**: 0 wrong reads in 3,315 rounds (663 runs) in five series on three hosts, among them 663
`SIGTERM` restarts of member 1 in round 2, the shape of the sighting. **The loops wrote less than the failing run**
(below): a median of about a sixth of its files per round in series 1 and 2, and of 27 to 55 % in series 3 to 5, where
28 of 1,220 rounds reached 2,000 files (the failing run's first round: 2,442). Which read path answered, what the read
gate saw, the member's applied index against the commit index at the read, and whose bytes were returned: **NOTRUN** (no
wrong read to examine).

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

[`loop.sh`](../../../scripts/evidence/k144/loop.sh): loops of
[`e3_capture.py`](../../../scripts/evidence/k144/e3_capture.py) `4` (that is, `tests/test_e3_catchup.py 4`, five rounds
per run; five loops in series 1 and 2, one in series 3 to 5) beside one loop each of the six tests that ran during the
failing gate's window (`test_k185_read_truncate`, `test_stop_blocked_stderr`, `test_pump_logging`, `test_d4_progress`,
`test_k33_bookkeeping`, `test_w159_apply_wait`).
The first wrong read would stop all loops and keep that run's stores and logs.

A restart of member 1 (the member outside group 2, the shape that failed) happens in round 2 (`SIGTERM`) of every run,
and in some round-5 `SIGKILL` restarts.

| series | host, E3 loops | tree | runs, rc 0 | rounds | restarts of member 1 (`SIGTERM` / `SIGKILL`) | wrong reads | neighbour runs, rc 0 |
|---|---|---|---|---|---|---|---|
| 1 | `fcstor010`, 5 | devel `0908af396` | 201 of 201 | 1,005 | 201 / 62 | 0 | 546 of 546 |
| 2 | `fcstor010`, 5 | `587e15d2c`, the tree that failed | 218 of 218 | 1,090 | 218 / 88 | 0 | 604 of 604 |
| 3 | `fcstor010`, 1 | `587e15d2c` | 66 of 66 | 330 | 66 / 25 | 0 | 1,481 of 1,481 |
| 4 | `fcstor013`, 1 | `587e15d2c` | 67 of 67 | 335 | 67 / 29 | 0 | 1,483 of 1,483 |
| 5 | `amd`, 1 | `587e15d2c` | 111 of 111 | 555 | 111 / 32 | 0 | 1,404 of 1,414 |

- Series 1 ran 69 minutes (18:47 to 19:56 EST) and was stopped by hand with the stop file; runs in flight finished.
  A run took 86 to 133 s. 469,156 files were acknowledged; no probe read was counted bad.
- Series 2 ran 77 minutes (19:57 to 21:14 EST) until its time limit. A run took 88 to 151 s. 508,998 files were
  acknowledged; no probe read was counted bad.
- Series 3 to 5 ran side by side for three hours (21:40 to 00:41 EST) until their time limit, with the same parameters.
  One E3 loop per host raised the files per round at the cost of rounds: about 400 rounds an hour on the three hosts
  together, against about 850 an hour on one host in series 1 and 2. Short runs before them to choose the number of E3
  loops (13 runs, 65 rounds) had no wrong read either; they are not in the table.
- Both trees: `tests/test_e3_catchup.py` and `tests/k33_daemons.py` are the same. Product code differs: from
  `587e15d2c` to `0908af396` come the K205 forward and RDMA cut changes, a batch of efficiency changes (one makes the
  retirement of queued ReadIndex requests linear, `22648521b`) and the K206 client fix. So series 1 alone says little
  about the failing tree.
- Capture check: with `K144_FORCE=1` one byte of the first compared read is flipped; the run then failed and wrote the
  bytes and the JSON (stat on each mount, second read, other mounts, `raft-status` of every member, differing ranges).
  Run on `fcstor010` only, not repeated in the port mode.

## Write rate against the failing run

Files acknowledged per round (`acked`, and `acked_while_down` while the victim was stopped), from the round lines:

| run | rounds counted | `acked` median (min to max) | `acked_while_down` median (min to max) | catch-up, s, median |
|---|---|---|---|---|
| failing gate, round 1 (round 2 printed no line) | 1 | 2,442 | 1,481 | 0.28 |
| series 1, all rounds | 1,005 | 428 (174 to 1,250) | 239 (65 to 1,072) | 0.43 |
| series 1, round 2 | 201 | 401 (205 to 1,140) | 224 (107 to 948) | 0.40 |
| series 2, all rounds | 1,090 | 411 (180 to 2,627) | 233 (57 to 1,691) | 0.43 |
| series 2, round 2 | 218 | 386 (233 to 1,530) | 222 (105 to 997) | 0.40 |
| series 3, all rounds | 330 | 1,338 (569 to 2,221) | 721 (253 to 1,578) | 0.46 |
| series 4, all rounds | 335 | 1,284 (561 to 2,465) | 708 (258 to 1,630) | 0.46 |
| series 5, all rounds | 555 | 670 (282 to 1,657) | 383 (104 to 1,017) | 0.43 |

Rounds with 2,000 acknowledged files or more: 3 in series 1 and 2, 8 in series 3, 20 in series 4, none in series 5. So
the returning member usually had less to catch up on, with fewer writes arriving, than in the one failing run seen. The
probe made 60,015 reads in the five series, every one right and none transient.

## Neighbour tests that failed (series 5, `amd` only)

None of the 4,114 neighbour runs on the two `fcstor` hosts failed (series 3 and 4 ran the same tree as `amd`). On
`amd`, 10 of 1,414 did. That host differs in its system, Python, compiler, libfuse, store disk and in the port mode on a
shared loopback (below); which of these matters, if any, was not examined. Each failed run's log is kept as
`run1/n-<test>-fail-<run>.log`.

| test | failed | what it reported |
|---|---|---|
| `test_w159_apply_wait` | 8 of 199 | nonzero `wait_timeouts_own` where 0 is required: a member answered BUSY after waiting for its own committed entry. The creates and unlinks themselves returned success |
| `test_stop_blocked_stderr` | 1 of 339 | an `efsd` had not exited 55 s after `SIGTERM` with its stderr pipe full |
| `test_pump_logging` | 1 of 121 | `data ops served but no iostats line` (2 against 4) |

## Whose bytes the old sightings returned (Nov 30)

**NOTRUN for all four sightings: no returned bytes were kept.** Asked: compare what each wrong `read()` returned with
every file of its run, to tell another file's content from stale, zero or unknown bytes. Looked on the ORCD shared home
(`sha256sum -c` of the Nov 19 `SHA256SUMS` passed) and listed the failing runs' work directories on `fstor007`: gone.

| sighting | file read | kept of the returned bytes | probe mount's log | writer mount's log |
|---|---|---|---|---|
| Nov 19, 3 members | `r1/w1-00651` | the word `mismatch` | 0 `inode-rpc: retry`, 0 `why=recv` | retries, no `why=recv` |
| Nov 19, 3 members | `r1/w1-00000` | the word `mismatch` | 0 and 0 | one `why=recv` (`type=47 rc=-6 nid=3`), 5.2 s before the probe mount started |
| Nov 19, 5 members | `r1/w0-00001` | the word `mismatch` | 0 and 0 | retries, no `why=recv` |
| Nov 29, 4 members | `r2/w2-00000` | length 47,831 (the full size), first difference at offset 0, not zeros there, second read right | not kept | not kept |

- Nov 19: `~/efs-artifacts/e3c-20261119/`: `first/run-{3-2,3-3,5-2}.log` and, under `mismatch-dirs/`, daemon and mount
  logs only. The harness of that day did not record length or offset.
- Nov 29: `fail-853.log` (above) holds the line quoted and no bytes.
- The inode number the probe mount saw, against the other mounts, was recorded in no sighting.

**From now on** a hit names the bytes: [`classify.py`](../../../scripts/evidence/k144/classify.py), run by
`e3_capture.py` for the first five hits of a run, compares the returned bytes with every name a writer set out to write
in the run: equal to a file, the start of a longer one, a shorter one padded with zeros, the XOR of two, or, per 128 KiB
block, a block of a file at offset 0, 128 KiB or 256 KiB; and says how many reads ago the same mount read that name. The
capture also records whether the inode numbers differ between mounts and every mount's `inode-rpc: retry` lines.
Checked on `fcstor013` (`587e15d2c` build): `K144_FORCE=other`, which answers a read with the file read before it, was
reported as equal to that file, read 1 read before; `K144_FORCE=1` (one byte flipped) as no file. `classify.py` run
alone checks each class on made-up files. The 5-loop series that was running on `fcstor013` uses it for runs started
after Nov 30 02:09:29 EST.

## Environment and reproduction

- No host is the gate's `fcstor007` (96 CPUs). `fcstor010` and `fcstor013`: 24 cores, gcc 11.5.0, Python 3.9.25,
  private copy of libfuse, stores under `/tmp` (`/dev/md0`), every loop in its own user, network, mount and pid
  namespace.
  `amd`: 32 CPUs, Ubuntu, gcc 15.2.0, Python 3.14.4, system libfuse 3.18.2, stores under `$HOME` (NVMe, ext4). It
  refuses unprivileged user namespaces, so no namespaces there: the host's loopback, 12 ports per loop in 18600 to 18699
  through [`gate_ports.py`](../../../scripts/evidence/k185/gate_ports.py); a sampler saw no daemon listener outside them.
- TCP on loopback (the E3 test sets it), buffered I/O, the harness's store quota.
- Load average: series 1 and 2 about 35 to 48. Series 3 to 5, 1-minute average sampled ten minutes in: 24.2
  (`fcstor010`), 27.5 (`fcstor013`), 29.5 (`amd`); 15-minute average at the end: 26.5, 25.5, 29.2.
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

Series 3 to 5 were built the same way (`587e15d2c`; on `amd` from `git archive`, the same blob check, 19 warnings):

| binary | `fcstor010` | `fcstor013` | `amd` |
|---|---|---|---|
| `efsd` | `0c6fc2985cc742971d8d158f8da04a5592b0d5230bb0b0f0cc58c016fc25dd5f` | `208c26f7870b79d828d15e5a89154b24a36ccba39cfbd7252ef12438d4ef72d9` | `e0fbd1bdb7ae20d469d3e5f97f917c6737cce5ea498c5895d9ac2fc33ef2711b` |
| `efs-fuse` | `3dbb7c57084cc22452b21e7a875f480b25d3644e4641e0a27e42db606527bedc` | `7bbc9a689cc808080b74a1a6167ccc07d1db7fb26f448bd9c6016567ca053580` | `ef8598e18455b182c25d959c9e28f7b6f254ddb5fd77894290921b9c7c9a5a13` |
| `efs-mgmt` | `6e2e50089eab09d1ff1db77857b17b259f9fc556b5acf79beed2f9f353b0886f` | `49647c38c1473aa062a20d149cd596d3ad184f864f9202c068e74384c10e9a70` | `3476f0cc4a047ea328dbf2574f893df7703ccab432ad74d24e57e15999d227cd` |
| `tests/faults/efsd` | `d381a15fbf6f0491185b4df8ffea2f5272f8295f0705e37510cdb7244317c4a2` | `1b62eaa62388afe4d4b4fd6c7a90a59f45ac386aa099bbfa5c18406cd3571ad0` | `87949dbfdfd5bbbf31d300efd6b8bc0b8ce791e5aba1431ba944ac77142df711` |

From the root of a built tree (for series 2 to 5, copy `scripts/evidence/k144/` into the `587e15d2c` tree, and for the
port mode `scripts/evidence/k185/gate_ports.py`):

```bash
make -j8 all test-bins tests/faults/efsd tests/faults/mapttl-client
sh scripts/evidence/k144/loop.sh /tmp/k144-out /tmp/k144-run 5 4500
```

Series 3 to 5 use `1 10800` in place of `5 4500`; on a host without user namespaces, set `PORTS=18600-18699`. In that
mode nothing kills what a timed-out test leaves behind: look for its daemons and mounts afterwards.
[`summary.py`](../../../scripts/evidence/k144/summary.py) `/tmp/k144-out` prints the counts and rates of these tables.

`runs.tsv` in the output directory holds one line per run; a hit leaves `stop` and `hit-*.tar.gz`. Delete the run
directory afterwards.

Logs of series 1 and 2: `fcstor010:~/efs-artifacts/k144-20261129b/` (`series1/`, `series2/`, `series*.summary`,
`sum.py`, `SHA256SUMS`, sha256 `06f03c61553bb235de86ed2a957968e11deaf731beede4e23f9f62fc338f4746`). Series 3 to 5, in a
directory per host with `run1/`, `run1.summary` and `SHA256SUMS`:

| host | directory | sha256 of `SHA256SUMS` |
|---|---|---|
| `fcstor010` | `~/efs-artifacts/k144-20261129c/fcstor010/` | `7f46ec8b3accda6c42e5a3f9d7f76503764441ef2a38df1b3eb9ff15b0d955f1` |
| `fcstor013` | `~/efs-artifacts/k144-20261129c/fcstor013/` | `c1e1d67beb0fea341ec21afecd7e278d32be5922409c4f4a080080ae2601464d` |
| `amd` | `~/efs-artifacts/k144-20261129c/amd/` | `7ece2c5a7684fced09db762c0b9a5b31780310874833f3ccb634412864dfe1fa` |

## Limits

- The hosts, their CPU counts and the load differ from the failing gate, which ran 8 jobs on 96 CPUs. One E3 loop
  beside the six neighbours, the tests of the failing window, still wrote a median of 27 to 55 % of the failing run's
  files per round. A loop with fewer neighbours, to write faster, was not run.
- The one sighting gives no rate, and no host showed it, so the runs say nothing about a difference between hosts.
  0 wrong reads here does not show the defect is gone on either tree.
- No tracing or status sampling ran beside the test, so member 1's applied and commit indices at the probe reads of
  these runs are not known; only the file counts and catch-up times above.
- A second series with the member's read-path tracing was not run: without a hit rate it would only change the timing.
