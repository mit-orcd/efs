# K538: k106_accept_starved all_starved, rates and red lines (Dec 24)

**Verdict: FAIL.** The red shows on a plain build, on devel and on 1.0. The reply note on this branch does **not** remove
it: no lower rate on the same host. The unit passes, so the narrow mechanism it models is closed; that mechanism is not
shown to be the whole cause, or the main one.

Row: [K538](../k/K538.md). Branch `claude/k538-reply-note` (not for merge as a repair of this red).

## Builds

| Arm | Commit |
|---|---|
| devel | `83c15128f0` |
| with change | `6994994b6a` (devel plus the unit, the reply note, the Makefile line) |
| 1.0 | tree of `d6c2a095ec` (v1.0.0-alpha), sent without history as `ecacc717ac` |

ORCD hosts, TCP on loopback, three members and one mount on one host, `tests/test_k106_accept_starved.py`, private
libfuse 3.18.3, stores under `/data1`. Each run alone on its host under a tracker hold.

```bash
make -j32 all tests/faults/efsd
EFS_STORE_ROOT=<run>/s TMPDIR=<run>/t K106_KEEP=1 python3 tests/test_k106_accept_starved.py all_starved   # 20 times
EFS_SAN_ONLY=k106_accept_starved bash tests/sanitizer_check.sh asan   # ASan form, 20 times
```

Read-back of the runs in the table below: a host copy of the test, after the 30 s down window, read through a second mount
every file whose call had failed. The committed test of this commit reads every file back (see "Read-back in the test").

## all_starved, plain, 20 runs

| Host | Arm | Red | With a down mark | Without |
|---|---|---|---|---|
| fcstor006 | devel | 4 | 3 | 1 |
| fcstor006 | with change | 7 | 5 | 2 |
| fcstor006 | 1.0 | 10 | 7 | 3 |
| node9901 | devel | 1 | 1 | 0 |
| node9901 | with change | 1 | 0 | 1 |

"Down mark" is a `node-dial-silent` or `node-waiter-cut` line in the mount log. Rates differ by host, so compare rows of
one host only. **What 20 runs tell apart:** 4, 7 and 10 of 20 do not prove a difference between devel, the change and
1.0; they show only that all three fail. A first series of 20 devel runs was NOTRUN
(`tests/faults/efsd` was not built) and is not counted.

1.0 also builds under ASan: `all_starved` 20 runs on fcstor003, 1 red (`fsync()` `EIO` at 32.6 s; one dial mark, one
waiter cut, a lookup ending `last_status=5`).

## End state of every red

34 reds from kept logs: the 23 of the table and the ASan run above; two ASan-build reds of `355ecfd277`; the red of
gate101 on fcstor004; and seven TSan reds of K480's trees (`c-2okr2b97`, `head-15`, `head-19`, `head-28`, `head-39`,
`head-40`, `base-33`; session local_4dfa1249).

- **Members:** in all 34 every member was refusing new connections from the start of the episode until after the last
  failed `fsync()` or `close()`.
- **`EIO` from `fsync()` between 30 and 40 s:** not in every run. Outside it: 1.0 run 1 (40.3 s), 1.0 run 15 (23.1 s),
  devel run 12 on fcstor006 (8.7 s), with change runs 3 and 6 (18.3 s, 18.0 s), K480 `head-19` (7.2 s). All but
  `head-19` also have an `fsync()` of 30 to 40 s; `head-19` has a `close()` flush of 30.8 s. A rule that needs every
  failed call in 30 to 40 s does not hold. See "The early returns".
- **Read-back** (the plain runs of the table): no file whose `fsync()` failed held anything but the written bytes.

### Table

One row per red, from its kept mount and member logs. "dial" is a `node-dial-silent` mark, "cut" a `node-waiter-cut`.
Every member's refusal starts at or before 0 s and ends at or after the last failed `fsync()` or `close()`. In
ASan-build and K480 runs member 3 shows an earlier short refusal too.

| Run | Marks | In order (kind, member, s after mount serves) | Unanswered dial to | Failed calls of 1 s or more (s) | last_status | Refusing: member:from-to (s) |
|---|---|---|---|---|---|---|
| 1.0, fcstor006, 10 | none | - | 1,2 | fsync:33.3 fsync:38.2 flush:34.1 flush:35.2 | - | 1:0-74 2:0-74 3:0-74 |
| 1.0, fcstor006, 12 | dial | dial3@5 dial1@8 dial2@13 | 1,2,3 | fsync:30.0 fsync:30.1 release:34.0 release:34.0 flush:30.4 flush:30.4 | - | 1:0-61 2:0-61 3:0-61 |
| 1.0, fcstor006, 13 | dial | dial3@5 dial1@10 dial2@15 | 1,2,3 | fsync:30.0 fsync:30.0 release:34.0 release:34.0 flush:30.4 flush:30.4 | - | 1:0-61 2:0-61 3:0-61 |
| 1.0, fcstor006, 15 | both | cut3@6 dial2@16 cut1@24 | 1 | fsync:23.1 fsync:30.0 release:34.0 flush:30.6 flush:30.4 | - | 1:0-61 2:0-61 3:0-61 |
| 1.0, fcstor006, 1 | none | - | 1,2 | fsync:33.5 fsync:40.3 flush:32.2 flush:35.4 | - | 1:0-76 2:0-76 3:0-76 |
| 1.0, fcstor006, 2 | both | dial2@12 dial1@17 cut3@20 | 1,2 | fsync:30.0 release:34.0 release:34.0 flush:30.4 | - | 1:0-60 2:0-60 3:0-60 |
| 1.0, fcstor006, 3 | dial | dial3@5 dial1@9 dial2@14 | 1,2,3 | fsync:30.0 fsync:30.0 release:34.0 flush:30.4 flush:30.4 | - | 1:0-61 2:0-61 3:0-61 |
| 1.0, fcstor006, 4 | both | dial1@11 dial2@16 cut3@22 | 1,2,3 | release:34.0 release:34.0 fsync:30.0 fsync:30.3 flush:30.4 flush:30.4 | - | 1:0-66 2:0-66 3:0-66 |
| 1.0, fcstor006, 5 | cut | cut3@6 cut1@21 | 1 | fsync:29.7 fsync:30.0 flush:30.4 flush:30.4 | - | 1:0-61 2:0-61 3:0-61 |
| 1.0, fcstor006, 6 | none | - | 3 | fsync:32.8 flush:33.0 | 255 | 1:0-66 2:0-66 3:0-66 |
| devel, fcstor006, 10 | none | - | 2 | lookup:30.0 release:30.1 fsync:31.6 flush:32.8 | 5 | 1:0-65 2:0-65 3:0-65 |
| devel, fcstor006, 12 | dial | dial1@6 dial2@13 dial1@48 dial2@50 dial3@55 dial1@73 dial3@74 dial2@74 | 1,2 | fsync:8.7 fsync:37.9 flush:39.2 flush:36.0 | - | 1:0-74 2:0-74 3:0-74 |
| devel, fcstor006, 13 | dial | dial3@5 dial1@10 dial2@15 | 1,2,3 | fsync:30.0 fsync:30.0 release:34.0 release:34.0 flush:30.4 flush:30.4 | - | 1:0-61 2:0-61 3:0-61 |
| devel, fcstor006, 8 | both | dial1@5 dial2@18 cut3@37 | 1,2 | fsync:30.0 fsync:30.9 flush:30.5 flush:36.4 | - | 1:0-67 2:0-67 3:0-67 |
| change, fcstor006, 11 | none | - | 1,2 | fsync:32.0 fsync:33.1 flush:30.8 flush:30.8 | - | 1:0-64 2:0-64 3:0-64 |
| change, fcstor006, 12 | cut | cut2@42 | 1,3 | fsync:30.0 fsync:30.0 release:30.5 release:30.5 flush:30.0 flush:30.0 | - | 1:0-60 2:0-60 3:0-60 |
| change, fcstor006, 13 | cut | cut2@42 | 1 | fsync:30.0 fsync:30.0 release:30.5 flush:30.0 flush:30.0 | - | 1:0-60 2:0-60 3:0-60 |
| change, fcstor006, 20 | dial | dial2@35 | 2,3 | fsync:30.0 release:30.9 fsync:35.0 release:36.2 flush:36.2 flush:31.2 | - | 1:0-66 2:0-66 3:0-66 |
| change, fcstor006, 3 | dial | dial1@5 dial1@72 dial2@72 | 1,2 | fsync:18.3 fsync:30.0 flush:35.0 flush:53.4 | - | 1:0-72 2:0-72 3:0-72 |
| change, fcstor006, 6 | dial | dial1@5 | 1,2 | fsync:18.0 fsync:30.0 flush:30.5 flush:44.4 | - | 1:0-63 2:0-63 3:0-63 |
| change, fcstor006, 7 | none | - | 1,3 | fsync:30.0 fsync:30.4 flush:30.4 flush:30.1 | - | 1:0-61 2:0-61 3:0-61 |
| 355ecfd277 ASan, fcstor006, 4 | both | dial3@10 cut1@41 dial2@46 | 1,2,3 | lookup:30.0 fsync:35.2 flush:30.6 | 7 | 1:0-71 2:0-71 3:-0,0--0,71 |
| 355ecfd277 trace ASan, fcstor006, 10 | dial | dial3@6 | 3 | lookup:30.0 fsync:35.2 flush:30.2 | 7 | 1:0-66 2:0-66 3:-0,0--0,66 |
| devel, node9901, 9 | both | dial1@6 dial2@11 cut3@17 | 1,2 | fsync:31.3 release:34.0 flush:30.4 | - | 1:0-62 2:0-62 3:0-62 |
| change, node9901, 8 | none | - | 1 | lookup:30.0 release:30.5 fsync:33.6 | 5 | 1:0-34 2:0-34 3:0-34 |
| 1.0 ASan, fcstor003, 17 | both | dial1@12 cut3@52 | 1,2,3 | lookup:21.4 fsync:32.6 release:39.7 flush:30.1 | 5 | 1:0-63 2:0-63 3:0-63 |
| K480 TSan, fstor007, head-19 | both | cut1@7 dial2@12 | 1,2,3 | fsync:7.2 flush:30.8 | 255 | 1:0-38 2:0-38 3:-0,0--0,38 |
| K480 TSan, fstor007, base-33 | both | cut3@6 dial2@11 | 1,2,3 | fsync:37.8 release:37.9 flush:30.6 | 255 | 1:0-69 2:0-69 3:-0,0--0,69 |
| K480 TSan, fstor007, head-39 | both | dial3@5 cut1@6 cut2@7 | 3 | lookup:30.0 fsync:30.3 release:34.0 flush:30.4 | 255 | 1:0-61 2:0-61 3:-1,0--0,61 |
| K480 TSan, fstor007, head-15 | dial | dial2@56 | 2,3 | fsync:37.7 flush:33.6 | 255 | 1:0-71 2:0-71 3:-1,0--0,71 |
| K480 TSan, fstor007, head-28 | none | - | 3 | fsync:33.3 fsync:35.3 flush:33.1 flush:33.1 | - | 1:0-69 2:0-69 3:-1,0--0,69 |
| K480 TSan, fstor007, head-40 | none | - | 3 | fsync:33.3 flush:32.8 | 255 | 1:0-66 2:0-66 3:-1,0--0,66 |
| K480 TSan, fstor007, c-2okr2b97 | cut | cut3@6 cut1@6 cut2@7 | 3 | lookup:30.0 fsync:30.3 release:34.0 flush:30.4 | 255 | 1:0-61 2:0-61 3:-1,0--0,61 |
| gate101 ASan, fcstor004 | both | dial2@8 dial1@15 cut3@18 | 1,2,3 | release:34.0 fsync:30.0 fsync:30.4 release:34.0 flush:30.4 flush:30.4 | - | 1:0-70 2:0-70 3:-0,0--0,70 |

### Read-back counts

Two kinds, counted apart. Only the first is a promise, and it has been read in **three reds so far**; the committed test
counts it at every further red.

| Which reads | Reds read back | Files of an earlier successful `fsync()` | Files of the failed call | Absent after a failed `open()` | Wrong or unreadable |
|---|---|---|---|---|---|
| Host-copy read-back (table above) | 24 of 34 | not read | 42 right | 4 | 0 |
| The test `f65507f8e6` (three further reds) | 3 of 3 | 27 of 27 right | 6 right | 0 | 0 |

The ten reds of the table not read back: the two `355ecfd277` ASan runs, gate101, and the seven of K480.

The three further reds: 20 runs of `all_starved` of 1.0 (tree of `d6c2a095ec`) with the test file of `f65507f8e6` on
fcstor003 gave 2 (the same file for that build), and one devel repeat loop gave 1.

| Run | Marks | In order (kind, member, s after mount serves) | Unanswered dial to | Failed calls of 1 s or more (s) | last_status | Refusing: member:from-to (s) |
|---|---|---|---|---|---|---|
| 1.0, fcstor003, 1 | both | dial2@6 cut3@49 | 1,2 | fsync:33.7 fsync:30.4 release:52.6 flush:31.9 flush:30.4 | - | 1:0-68 2:0-68 3:0-68 |
| 1.0, fcstor003, 3 | both | cut3@12 dial1@17 dial2@22 | 1,2,3 | fsync:30.0 getattr:13.7 release:34.0 release:34.0 fsync:30.0 flush:30.4 flush:30.4 | - | 1:0-66 2:0-66 3:0-66 |
| devel, fcstor003, 1 | dial | dial3@5 dial1@10 dial2@15 | 1,2,3 | fsync:30.0 fsync:30.0 release:34.0 release:34.0 flush:30.4 flush:30.4 | - | 1:0-61 2:0-61 3:0-61 |

## Read-back in the test

Commit `f65507f8e6` (tests only, on devel; on this branch as a cherry-pick): after the members accept again a second mount reads
every file. A successful `fsync()` requires the 65536 bytes; a failed call leaves nothing or those bytes. One line
`K106 accept starved: end state: ...` gives the EIOs, how many members refused and for how long, and the read-back.
On fcstor003, plain: `all_starved` 3 runs, `one_healthy` 2 and the whole entry 1 green; with the expected last byte
changed to `y`, red (`fsync()ed 0/122 right`). A natural red, first try of a repeat loop, printed:

```
K106 accept starved: end state: all_starved: EIO ['fsync@30.0s after 30.0s', 'fsync@30.0s after 30.0s'] of 2; members refusing 3/3 from 0 to 60.4 s; read-back: fsync()ed 10/10 right, failed files old 0 new 2 other []
```

## The test's time and sanitizer runs

fstor007, shared host (load 8 to 12), whole entry, plain, three runs each, alternating:

| Test | Runs (s) | Mean |
|---|---|---|
| before (`83c15128f0`) | 19.5, 24.1, 19.3 | 21.0 |
| with read-back (`f65507f8e6`) | 23.1, 26.2, 30.0 | 26.4 |

All six green. `make test-long` runs only `handover`, which has no writer and so no read-back: its budget row is
untouched. The sanitizer lists run the whole entry, once each with the new test:

- ASan: PASS (61 s with the read-back; 51 s with the test before it, `83c15128f0`).
- TSan: before, PASS (44 s), one run. With the read-back, **FAIL** (74 s), and it is this row's red, not a race report: no `ThreadSanitizer` warning; `all_starved` printed
  `EIO ['open@35.0s after 35.0s', 'fsync@36.8s after 36.8s'] of 2; members refusing 3/3 from 0 to 67.8 s; read-back:
  fsync()ed 8/8 right, failed files old 1 new 1 other []`. Not run again.

## The gate's judge and these runs

The judge of parts 2 and 3 (`scripts/evidence/gate101/p3_judge.py`) names a state, never a build, and since Dec 24 it
accepts K538 only (in 60 runs under each sanitizer at `05914b7589` the 10 K538 reds were all accepted by name, a red of
another shape was refused). K541's end was seen once in 34 read-bearing TSan runs on Dec 24; not accepted: an early `EIO`
is a plain red. Read-bearing: test variants with one more log read before each starved dial; that run returned `EIO` at
11.7 s after "giving up" at attempt 4 (kept store `c-4rpoloag` on fstor007). `head-19` meets every condition of
K541 (three members refused through the call, "giving up" at attempt 4 just before, 7.9 s) and would now be such a red.
Whether K480's change makes such runs more frequent is a question of counts; K480 is not in 1.0.1.

## A third early end (K541 end (c))

1.0 build with this test, fcstor003, `all_starved`: `fsync()` returned `EIO` 22.6 s after the first refused connection,
all three members refusing from 0 to the end. The mount marked node 1 down at 11.8 s after `fuse serving`; at 22.7 s:

```
put_fragments ino=40961 ... nodes=1,2,3: degraded acknowledgement, fragment 1 for node 2 not acknowledged; published degraded
fsync ino=40961 ... nodes=1,2,3 fragments=PMD: 1 of 3 durable; need 2 (rc=-1)
```

By source (`src/client/data_commit.c`, the same in 1.0 and devel): the COMMIT of node 1's fragment is a job of its own
(`commit_one`). With node 1 marked down it gets no connection, the one re-probe fails at once, and the job ends. No
bound or count is reached: the round's wait ends because every job has ended, so the sweep may judge, finds one durable
fragment (node 3), one pending (node 1), one never acknowledged (node 2), and returns `EFS_ERR_IO`. As in K541, a down
mark ends the call before the 30 s of D64; unlike it, the PUT itself succeeded.

The test prints it as `end=commit-cut` when the mount log has the `fsync ino=N ... 1 of 3 durable; need 2 (rc=-1)`
line, the same object's `published degraded` line, and a `node-dial-silent: node=M marked down` line for one of its
members within 30 s before the return. The judge does not accept it, like every early end.

## What the caller sees

`fsync()` returns -1 with `EIO`; `close()` of the same file fails too; some runs also fail a lookup at 30 s. Most failed
`fsync()` calls return after 30 to 40 s; some return after 7 to 23 s (see "The early returns").

Read-back of plain reds in the table (files of failed calls only): 23 runs read back, 41 files right (the 65536 bytes),
3 absent after a failed `open()`, 0 other. The one ASan red read back adds 1 right and 1 absent. Files of earlier
successful `fsync()` calls were read in three further reds only (see "Read-back counts").

## The early returns

Rule asked of each: at least 30 s from the last progress the mount logged for the file, or, with no such line, from the
first refused connection of the episode. None of these runs logs progress for the failed file (`put-early-exit ... acks=0`
is none), so the clock runs from the first refusal. All members and the mount ran on one host; log times are its wall
clock, call durations its monotonic clock.

- Refusal: the first `accept-starved: set` line of the member logs (`n1.log` to `n3.log`).
- Return: the mount log's `reply-eio call=ll_fsync_run ms=N` line. Start: that time minus N.

The same on the table's scale (seconds after `fuse serving`), with the marks logged before the return:

| Run | Refusing from | `fsync()` start | Return | Marks before the return | Branch |
|---|---|---|---|---|---|
| 1.0, fcstor006, 15 | 0.15 | 0.14 | 23.3 | cut 3 at 6, dial 2 at 16 (cut 1 at 24 is later) | fewer than 2 live |
| devel, fcstor006, 12 | 0.15 | 0.16 | 8.8 | dial 1 at 6 (dial 2 at 13 is later) | 4 attempts |
| K480 `head-19` | -0.5 (member 3; cleared after 0.1 s, refusing again from 0.16), 0.11 | 0.16 | 7.4 | cut 1 at 7 | 4 attempts |
| with change, 3 | 0.15 | 0.14 | 18.4 | dial 1 at 5 (member 2's dial unanswered at 10) | 4 attempts |
| with change, 6 | 0.15 | 0.14 | 18.2 | dial 1 at 5 (member 2's dial unanswered at 10) | 4 attempts |
| 1.0, fcstor006, 1 | 0.14 | 0.14 | 40.4 | none | 30 s not undercut |

**1.0 returns early too:** its run 15 got `EIO` from `fsync()` 23.1 s after the call began, before 30 s had passed.

The same on the wall clock:

| Run | Refusing from | Call start | Return | Seconds on the clock | 30 s or more |
|---|---|---|---|---|---|
| devel, fcstor006, 12 | 07:32:32.098 | 07:32:32.107 | 07:32:40.800 | 8.7 | no |
| K480 `head-19`, fstor007 | 07:12:28.866 (member 3; all three lasting from 29.472 to 29.533) | 07:12:29.526 | 07:12:36.752 | 7.9 (7.3) | no |
| with change, fcstor006, 3 | 07:38:03.142 | 07:38:03.137 | 07:38:21.411 | 18.3 | no |
| with change, fcstor006, 6 | 07:40:09.296 | 07:40:09.291 | 07:40:27.314 | 18.0 | no |
| 1.0, fcstor006, 15 | 07:20:54.438 | 07:20:54.432 | 07:21:17.548 | 23.1 | no |
| 1.0, fcstor006, 1 | 07:04:41.235 | 07:04:41.230 | 07:05:21.519 | 40.3 | yes |

So five runs fail the rule, one of them on 1.0. In `head-19` member 3 cleared once, 0.1 s after its first refusal, and
refused again from 07:12:29.527, before the failed call returned: all three members refused throughout it.

The lines before each early reply:

```
devel 12:   node-dial-silent: node=1 marked down (07:32:37.957)
            put_fragments ino=45057 ... attempt 4 failed: network error (efs_rc=-6) — retrying (40.356)
            put_fragments ino=45057 ... attempt 5 failed: network error (efs_rc=-6) — giving up (40.800)
head-19:    node-waiter-cut: node=1 (07:12:35.985)
            put_fragments ino=53249 ... attempt 1 (35.987), 2, 3, then attempt 4 ... — giving up (36.752)
change 3:   node-dial-silent: node=1 marked down (07:38:08.149)
            put_fragments ino=36865 ... attempt 18 failed: network error (efs_rc=-6) — giving up (21.411)
change 6:   node-dial-silent: node=1 marked down (07:40:14.304)
            put_fragments ino=36865 ... attempt 21 failed: network error (efs_rc=-6) — giving up (27.314)
1.0 15:     node-waiter-cut: node=3 (07:21:00.436), node-dial-silent: node=2 marked down (10.496)
            put_fragments ino=36865 chunk=0: only 1/3 peers live, cannot reach EC quorum — failing fast (17.548)
```

**Which path, by source.** All are the fragment PUT retry loop in `src/client/write.c`, which has two ends of its own that
do not wait for the 30 s of D64:

- `give_up = hard_attempts >= 4 || ...`: four failed attempts that count return the last error (`EFS_ERR_NET`). Devel
  run 12, `head-19` and both runs with the change. A down mark makes an attempt fail at once, so the four go by in under
  a second after it (100, 200 and 400 ms pauses).
- `live < 2`: fewer than two of the three members are not marked down, "failing fast" with `EFS_ERR_NO_QUORUM`. 1.0 run 15.

So the down mark is what lets the call end early, through either branch. Both branches are in 1.0 (`d6c2a095ec`); devel
has in addition a wait before them when fewer than two members are usable (K387). 1.0 run 15 did not take devel run 12's
branch.

## The red's lines in an untraced build

A marked red (devel, fcstor006, run 12), in order:

```
efs-fuse: node 2 did not answer the protocol 27 declaration (rc=-6) (older daemon or down)
efs-fuse: node 1 did not answer the protocol 27 declaration (rc=-6) (older daemon or down)
node-dial-silent: node=1 marked down, other dials ended=1 waits ended=0
reply-eio call=ll_fsync_run ms=8693
...
node-dial-silent: node=3 marked down, other dials ended=0 waits ended=2
AssertionError: write()/fsync()/close() failed: (start s, call, duration s, errno) [(0.1, 'fsync', 8.7, 5), (0.1, 'fsync', 37.9, 5)]
```

An unmarked red (devel, fcstor006, run 10): one unanswered declaration, then
`retry-stop type=43 attempts=28 reason=deadline last_status=5 elapsed_ms=29999`, `reply-eio call=ll_lookup ms=30000`,
`reply-eio call=ll_fsync_run ms=31642`. Other unmarked reds show only unanswered declarations,
`conn pool node=N checkout deadline reached` and `reply-eio` at 30 s.

**No set of plain-log lines tells the K538 red from the others.** Some reds have no mark, and whether a marked member had
answered inside the dial's window is not logged by an untraced build. 1.0 words the dial line differently
(`refused or did not answer the protocol 26 declaration ... incompatible server`).

## Trace build

Branch `claude/k106-trace` (`1cd9ef6daf`, on `355ecfd277`; never merged) adds prints in `src/server/handler.c` and
`src/client/node_cache.c` for each request's handling and each reply noted. Build it like any tree (`make`) and run the
test as above with `K106_KEEP=1`; the lines are in the kept store's mount and member logs.

## Unit and member cells

- `tests/test_node_waiter_cut.py answers_command`: red (abort, `node-dial-silent`) on `6358e6f420`, green with the change,
  three solo runs 0.19 s on node9900.
- The slicing tests that copy the changed functions pass on node9900 with a one-line stub each.
- `cell_frozen.py`, `cell_killed.py` (K387's copies) and `test_k109_stalled_member_unmount.py` on node9901, three rounds,
  devel and change alternating: 18 of 18 rc 0. The frozen member was marked 10.55 to 10.58 s after `fuse serving` on both.

## By reading only, not shown to matter

The change notes replies of `EFS_MSG_RAFT_MKFS` (type 95) only. Other receive sites in `inode_rpc.c` note nothing either:
readdir, writer view, publication, lane writer view and bootstrap, getchunks, the dual ladder, receipt query, snapshot
query.

## Kept

fcstor006 `/data1/01/k387k538-{549660,569546,591211}`, node9901 `/data1/efs/runs/k387k538-{129276,193966}`, run logs in
`~/orcd/scratch/efs/k387land/`.

## Not done

TSan of the unit, a traced `all_starved` red with the change, a unit for the waiter-cut path, the repair as a `src`-only
commit (they wait for 1.2).
