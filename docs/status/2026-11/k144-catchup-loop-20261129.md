# K144: loop of the E3 catch-up test under load after the Nov 29 sighting (Nov 29 and 30 2026)

Purpose: reproduce [K144](../k/K144.md) (blocks alpha) again and capture the first wrong read. Facts only, no fix, no
product change. Earlier attempt: [Nov 20](k144-returning-read-20261120.md).

Verdict: **REPRODUCED** (Nov 30, series 6): one wrong read in 4,742 rounds (949 runs) in six series on three hosts,
with stores, member and mount logs and the returned bytes kept. The read returned the first 2,896 bytes of the file the
same mount had read just before, then its own ([below](#the-hit-nov-30-in-posix-terms)). **The mechanism of the hit is
not shown.** The same shape is reproduced on that host with no fault in efs, by a `fork()` in the reading process during
the `read()` ([below](#the-same-shape-with-no-fault-in-efs-fork-during-the-read)); whether that is what happened in the
hit or in the sighting is inference.
Series 1 to 5 had no wrong read in 3,315 rounds. The loops wrote less than the Nov 29 failing run
([rates](#write-rate-against-the-failing-run)); the hit came in a series with a median of 427 files per round against
that run's 2,442.

## The hit (Nov 30), in POSIX terms

Run 55 of the first E3 loop of series 6 (`fcstor013`, `587e15d2c`), round 3, 08:20:29 UTC:

- Call: open and `read()` of a whole acknowledged file (`r3/w0-00001`, 47,831 bytes) through a new mount on member 2,
  after its `SIGTERM` restart: the read returned about 0.40 s after the member logged `raft-host: up` (08:20:28.925),
  1.22 s on the test's clock, which starts when the restart call returns.
- Returned: success, 47,831 bytes. **Bytes 0 to 2,895 are bytes 0 to 2,895 of `r3/w2-00000`** (another file, 55,750
  bytes); bytes 2,896 to the end are the written ones. No errno.
- Expected: the written bytes, or a wait or an error.
- `r3/w2-00000` is the file the same mount had read immediately before. The wrong `read()` was the mount's **second**
  read of `r3/w0-00001`: the first, among its 28 earlier successful reads, returned the written bytes.
- A further read on the same mount, made right afterwards, was right; so was a read through the surviving member's mount.
  Both mounts gave inode 16885, the size 47,831 and the same mtime.
- The probe mount's log holds no line between `fuse serving` and its unmount: no retry, timeout or error.
- In the stores, each of the two files has its fragment 0 on node 4, fragment 1 on node 1 and fragment 2 on node 2 (the
  returning member), and each file's first bytes were found at the start of its fragments 0 and 2.

Not shown: where the 2,896 bytes were taken from (a client buffer still holding the previous reply, a reply that arrived
late into a reused buffer, or a server), which fragment replies the mount used, which read path answered, what the
member's read gate saw (Raft indices were sampled after the read: member 2, group 0, applied 12,809 of a leader's commit
12,828), and whether the Nov 29 sighting was the same thing. That one read a file of the same size, also got the full
length, wrong from offset 0, and a right second read; its bytes were not kept.

### What the kept bytes, stores and logs show

- **Bytes.** The wrong range starts at 0 and ends at exactly 2,896: no byte on either side agrees by chance. Probes of
  24 bytes at offsets 0, 1,436, 1,448 and 2,872 of the wrong range were looked up at any offset of all 45,000 payloads
  of the run's name space (the wanted file's included): each occurs only in `r3/w2-00000` at the same offset. No XOR of
  two payloads explains the start, there is no zero run (6 zero bytes) and no header in front. Neither 2,896, 1,448 nor
  1,200 occurs as a word in `src/` or `include/` of `587e15d2c`, and no log of the run contains 2,896 or 1,448
  (loopback MTU 65,536).
- **Stores.** All three fragments of inode 16885 (nodes 4, 1 and 2) and of inode 12789 are byte-exact (D1 the file
  padded with zeros, D2 zeros, P equal to D1), one generation each, written at 08:20:23.451 and .482, before member 2's stop
  (it relinquished leadership at .643), and not modified since (mtime equals ctime). So the stored data is right; the
  wrong bytes arose while serving or receiving that one read.
- **Member logs.** After the restart no member log names either inode or generation. Member 2: started 28.867,
  `raft-host: up` 28.925, catch-up applies to 29.128, query restore to 29.243, the read at 29.320, a rebuild of another
  file's fragment onto it at 29.655, no `BUSY`, `NOT_PRIMARY` or closed-connection line. The packer's minimum age is
  60 s and the garbage collector removed nothing.
- **Not recorded:** which fragment requests the read made and who answered, bytes and timing of replies, whether parity
  was asked, new connections between the two reads, FUSE `READ` offsets and sizes, which client path answered. The mount
  log has no `read reply zero-copy active` line, so no read on it took that path.
- **Against the passing rounds of the run** (all `SIGTERM`, membership fetched from node 1): the probe mount started 128,
  42 and 72 ms after `raft-host: up` in rounds 1 to 3 and was serving after 132, 97 and 128 ms; rounds 1 and 2 had 30
  and 15 probe reads, all right; round 3 had 28 right ones, then the wrong one 395 ms after the member was up.
- **A reading tried and refuted:** the client's reply buffer and the decode scratch both take slot 0 of
  `reply_buffer_get`, but [`reply_buffers.h`](../../../src/client/reply_buffers.h) keeps its state `static`, so the two
  files have separate buffers (the tested `efs-fuse` has two `reply_buffers_key` symbols).
- **Placement, all 29 reads of the probe mount** (kept stores): only the five files written before the restart
  (23.443 to 23.485) have a fragment on member 2: `r3/w0-00000` none, `r3/w1-00000` and `r3/w1-00001` their D2,
  `r3/w2-00000` and `r3/w0-00001` their parity (both: D1 node 4, D2 node 1). The newest files (29.059 to 29.189, all
  over 64 KiB) have none there. Four of the five known wrong reads are of a writer's first or second file (`-00000`,
  `-00001`; the exception is `r1/w1-00651`).
- **Reads traced in other runs, all of them right** (30 mounts under `strace`,
  [`trace_reads.py`](../../../scripts/evidence/k144/trace_reads.py)): each read of a file under 64 KiB, first (249) and
  repeated (249), was received from two members, on each 4, 1, 1, 32 and 65,536 bytes; no receive of 2,896 bytes. This
  says nothing about the hit's own read, which was not traced.

### The same shape with no fault in efs: fork() during the read

`open(2)` of the Linux manual says `O_DIRECT` I/O must never run concurrently with `fork(2)` when the buffer is in a
private mapping (the heap included). On `fcstor013` the FUSE module of kernel `5.14.0-687.39.1.el9_8.x86_64` imports
`iov_iter_get_pages2`, and the client sets direct I/O on every regular file's open (`fuse_fi_direct_io` in
[`efs_fuse/open.c`](../../../src/client/efs_fuse/open.c), read at `587e15d2c`).
[`fork_read.py`](../../../scripts/evidence/k144/fork_read.py) `600` (sha256 `6d9d30429f27...735f`; series 6 binaries;
3 members, one mount, two files with the hit's names and sizes; own user, network, mount and pid namespace; buffered
open, TCP):

- Call: `preadv()` of the 47,831-byte file into private anonymous memory at byte 1,200, the memory filled beforehand
  with random bytes; `efs-fuse` held by `SIGSTOP` so that the read is in flight, then `SIGCONT`.
- With a `fork()` during the call and then one byte stored by the parent in the buffer's first page, below the read
  range: success, full count, no errno, **bytes 0 to 2,895 of the range are the buffer's old bytes, the rest the
  file's: 100 of 100.** The old bytes are random bytes the file system never saw.
- Expected by an application that does not fork: the file's bytes. All right in 100 of 100 each: no action, `fork()`
  alone, the store alone, `posix_spawn()` followed by the store.

```bash
TRIALS=100 unshare -rnmpf --mount-proc --kill-child sh -c "ip link set lo up && exec python3 -u scripts/evidence/k144/fork_read.py 600"
```

The script's second part leaves the deliberate store out (one thread looping `Path.read_bytes()` over the two files,
three threads allocating, `efs-mgmt raft-status` in a loop, against the same command by `posix_spawn`): a 10 s smoke
of each had no wrong read in 1,164 and 1,314 reads; the 600 s runs were still going when this was written (NOTRUN as a
result).

How this meets the E3 test, **inference except where marked**: the test's main thread runs `efs-mgmt raft-status` with
`subprocess.run` about every 0.2 s while the prober thread reads the returning member's mount (read in the test), and on
Python 3.9.25 that call is a `clone` without `CLONE_VM`, a full fork (measured with `strace`). A heap buffer there ends
its first page after a multiple of 16 bytes, as 2,896 is; a freed and reused buffer would hold the previous file's bytes
at offset 0, which is what came back. All five known wrong reads came from the probe mount during catch-up. Not known:
the hit's buffer address and whether a child started during that read (neither was recorded), which store by the parent
separated the page, and the kernel and Python of the other sighting hosts (NOTRUN). If this is the cause, a program that
forks in one thread while another reads from efs can see it on such a kernel, whatever efs sends.

**The next hit decides.** Since 04:21 EST the capture records the returned buffer's distance to its next 4,096 boundary
(`page_remainder`), the read's start and end and the child processes overlapping it (checked on `fcstor013` with both
forced modes). Under this reading the wrong range ends at `page_remainder`, or a few bytes before it by chance, and a
child overlaps the read; either one false refutes it for that hit.

## The sighting, in POSIX terms

From the gate log on `587e15d2c` (`fcstor007`, 8-job gate;
`~/efs-artifacts/gate-budget-release-20261129/dev/gate-3/fail-853.log`, sha256
`24c9e15427bef25eff0c3a8ad4376de5df61a8978237e485c8e037fb7b12b412`):

- Call: open and `read()` of a whole acknowledged file (`r2/w2-00000`, 47,831 bytes) through a new mount on member 1,
  after a `SIGTERM` restart (4 members, round 2), 0.46 s on the test's clock, which starts when the restart call
  returns.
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
| 6 | `fcstor013`, 5 | `587e15d2c` | 285 of 286 | 1,427 | 286 / 108 | **1** | 782 of 782 |

- Series 1 ran 69 minutes (18:47 to 19:56 EST) and was stopped by hand with the stop file; runs in flight finished.
  A run took 86 to 133 s. 469,156 files were acknowledged; no probe read was counted bad.
- Series 2 ran 77 minutes (19:57 to 21:14 EST) until its time limit. A run took 88 to 151 s. 508,998 files were
  acknowledged; no probe read was counted bad.
- Series 3 to 5 ran side by side for three hours (21:40 to 00:41 EST) until their time limit, with the same parameters.
  One E3 loop per host raised the files per round at the cost of rounds: about 400 rounds an hour on the three hosts
  together, against about 850 an hour on one host in series 1 and 2. Short runs before them to choose the number of E3
  loops (13 runs, 65 rounds) had no wrong read either; they are not in the table.
- Series 6 ran 98 minutes from 01:43 EST until its hit stopped it (the loop starts no run after a hit). The capture was
  replaced at 02:09:29 EST by one that compares the returned bytes with every file of the run in whole blocks; it found
  none for this hit. The search for a stretch of another file
  ([`classify.py`](../../../scripts/evidence/k144/classify.py), "spans") was added after the hit and run on the kept
  bytes.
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
| series 6, rounds that finished | 1,427 | 427 (200 to 1,553) | 244 (50 to 1,071) | 0.42 |

Rounds with 2,000 acknowledged files or more: 3 in series 1 and 2, 8 in series 3, 20 in series 4, none in series 5 or
6. So the returning member usually had less to catch up on, with fewer writes arriving, than in the Nov 29 failing run.
In the rounds that finished the probe made 83,940 reads, every one right and none transient (the round of the hit
printed no count).

## Neighbour tests that failed (series 5, `amd` only)

None of the 4,896 neighbour runs on the two `fcstor` hosts failed (series 3, 4 and 6 ran the same tree as `amd`). On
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
in the run: equal to a file, the start of a longer one, a shorter one padded with zeros, the XOR of two, per 128 KiB
block a block of a file at offset 0, 128 KiB or 256 KiB, and, from each place where the bytes depart from the written
ones, how far they equal a stretch of another file; and says how many reads ago the same mount read that name. The
capture also records whether the inode numbers differ between mounts and every mount's `inode-rpc: retry` lines. The
first version (all but the last comparison) was checked on `fcstor013`: `K144_FORCE=other`, which answers a read with
the file read before it, was reported as equal to that file, read 1 read before; `K144_FORCE=1` (one byte flipped) as no
file. `classify.py` run alone checks each comparison on made-up files; given the `1.json` of a hit it classifies the
`1.got` beside it.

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

Series 6 ran on `fcstor013` on a rebuild of `587e15d2c` (Nov 30 01:42 EST; the series 4 tree had been deleted;
same method, 1,514 files checked with 0 differences, 10 warnings), so its hashes differ from the column above:
`efsd` `ab5fd0dfe1e6e50659a8c224eae78a433350a97a72396508c28c10d968d323d8`,
`efs-fuse` `25fc1a2c7790635bce13283c48f8e1a31242136df470375bdb842494906c6a75`,
`efs-mgmt` `7bf7342be066d542ccfd830ecba2ea76fbbdc20b1034e21639513d95395202fb`,
`tests/faults/efsd` `b7fc2de46c6db163e4dd914a5192e345c7a75fda592d83ea2d603be8b1709859`.

Since Nov 30 loops run on `fcstor013` (not yet in the tables): series 7 (from 03:35 EST), the series 6 parameters in a
new directory, and loops aimed at the hit's shape (from about 04:00), one E3 loop each and no neighbours, with
`K144_SHAPE=6` (after every restart six fresh mounts on the restarted member reading files two at a time, each pair
twice: runs 1 to 4 the newest 20 and first 10 acknowledged files, later runs the first 6 three times over and the newest
12). These extra mounts read on the test's main thread, during which the test starts no process, so by the reading above
they cannot show a wrong read; from 04:21 one such loop adds `K144_SHAPE_FORK=1` (a second thread runs `raft-status` in
a loop meanwhile). Two earlier ones set `K144_PROBE_FUSE` for the extra mounts and the test's probe mount to
[`strace-fuse.sh`](../../../scripts/evidence/k144/strace-fuse.sh) (records every FUSE request and reply and every socket
receive with its count) or to an AddressSanitizer build of the same tree's `efs-fuse` (`make CC=WRAPPER efs-fuse`, the
wrapper adding `-fsanitize=address -march=x86-64-v3 -fno-omit-frame-pointer` to `gcc`; sha256
`8967897c097b743a3d41e4ebc9d0689c95b709c2b0ff0943a69cb003ab1d11f7`; `ASAN_OPTIONS=detect_leaks=0`; stopped about
04:23 for the forking loop, no wrong read, no report; a sanitizer in `efs-fuse` could not see the reading above). One
full run of each of the two passed first. Tracing and the sanitizer change timing.

```bash
K144_SHAPE=6 K144_PROBE_FUSE=$PWD/scripts/evidence/k144/strace-fuse.sh NEIGHBOURS= sh scripts/evidence/k144/loop.sh /tmp/k144-out-strace /tmp/k144-run-strace 1 43200
```

From the root of a built tree (for series 2 to 6, copy `scripts/evidence/k144/` into the `587e15d2c` tree, and for the
port mode `scripts/evidence/k185/gate_ports.py`):

```bash
make -j8 all test-bins tests/faults/efsd tests/faults/mapttl-client
sh scripts/evidence/k144/loop.sh /tmp/k144-out /tmp/k144-run 5 4500
```

Series 6 used `5 43200` on its own build (below). `python3 scripts/evidence/k144/classify.py HITDIR/1.json` repeats
the identification of a kept hit. Series 3 to 5 use `1 10800` in place of `5 4500`; on a host without user namespaces,
set `PORTS=18600-18699`. In that mode nothing kills what a timed-out test leaves behind: look for its daemons and mounts
afterwards. [`summary.py`](../../../scripts/evidence/k144/summary.py) `/tmp/k144-out` prints the counts and rates of
these tables.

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

**Kept for the open K144 investigation**, `fcstor013` and the ORCD shared home, directory
`~/efs-artifacts/k144-20261130/fcstor013/vol1/`: `hit-1-55.tar.gz` (the run's whole work directory: four stores, member
and mount logs; 406 MB, sha256 `f66937bb5cb10e73c9ed5df0c4610abee028f0c9caa0ec730afd891e15797edf`),
`hit-1-55-capture/` (`1.got` sha256 `568c0fd4d7abac649013bc72d4734cb624f7bf5562d887cf488f1da098be5392`, `1.json`
`79db18ffb7aed7c275c3db36e1132fe004276db9f71b4a753e1d07a2f6d9b1dd`, `classify.out`), `e3-1-55.log`, `runs.tsv`.

## Limits

- The hosts, their CPU counts and the load differ from the failing gate, which ran 8 jobs on 96 CPUs. One E3 loop
  beside the six neighbours, the tests of the failing window, still wrote a median of 27 to 55 % of the failing run's
  files per round. A loop with fewer neighbours, to write faster, was not run.
- One hit in 4,742 rounds gives no usable rate and says nothing about a difference between hosts or trees; devel
  `0908af396` was run for 1,005 rounds only (series 1).
- No tracing or status sampling ran beside the test, so member 1's applied and commit indices at the probe reads of
  these runs are not known; only the file counts and catch-up times above.
- A second series with the member's read-path tracing was not run: without a hit rate it would only change the timing.
