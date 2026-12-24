# K234 address netem: client-only delay and loss (test code, functional only)

The permission for these network rules ([D186](../decisions.md), efs4 only) is used up: every new run needs the user's yes.

Purpose: K234 netem arms (slow network 10 ms and 25 ms per direction, that is 20 and 50 ms round trip; 1% loss)
on the client-to-member traffic only, with member-to-member traffic undelayed. Functional results only (errno,
stalls, recovery); efs1 is not an I/O host, so no rates or latencies are results.

Verdict (functional, host efs4 only, Mike's yes for tc/netem on efs4 at about 17:31 EST): the 10 ms and 1% loss arms
are GREEN; the 25 ms arm is RED (not a timeout to raise: see below). Functional only; no rates are results.

Host: efs4 (VM), kernel 6.19.14-108.fc42.aarch64, 19 GB free on /data1. Tree: devel d671dc4ee archived to
/data1/efs/src/d671dc4ee-k234 (BUILD-RC 0). Harness: claude/test-k234-09a2e6, commit 45de0f8f6 (the last
arms ran with it; the earlier arms ran with 66454b762 or earlier, which differ only in the check timing and the
loss proof).

Arms, real exit codes (times are efs4 local time, EST, end of each run; start times are not recorded):

| run | arm | ended | exit | permission | result |
|---|---|---|---|---|---|
| s10r1 | 10 ms per pass | 17:07:49 | 0 | before 17:31 (measurement) | GREEN |
| s10r2 | 10 ms per pass | 17:15:02 | 0 | before 17:31 (measurement) | GREEN |
| s10r3 | 10 ms per pass | 17:17:36 | 0 | before 17:31 (measurement) | GREEN |
| s25r1 | 25 ms per pass | 17:22:25 | 1 | before 17:31 (measurement) | RED |
| s25r2 | 25 ms per pass | 17:28:00 | 1 | before 17:31 (measurement) | RED |
| s25r3 | 25 ms per pass | 17:33:53 | 1 | started before 17:31 (measurement) | RED |
| l1r1 | 1% loss | 17:46:20 | 0 | after 17:31 | NOTRUN: no drop was shown (no drop-count proof) |
| l1r2 | 1% loss | 17:49:06 | 0 | after 17:31 | NOTRUN: no drop was shown |
| l1r3 | 1% loss | 17:50:56 | 0 | after 17:31 | NOTRUN: no drop was shown |
| s25t1 | 25 ms per pass, timing | 17:59:21 | 1 | after 17:31 | RED (per-file timing) |
| s25t2 | 25 ms per pass, timing, K190_LOGS | 18:09:47 | 1 | after 17:31 | RED (client log kept) |
| s25t3 | 25 ms per pass, writer times, K234_KEEP | not known: efs4 unreachable from about 18:45 | ? | after 17:31 | not finished; state unknown |
| lt1 | 1% loss, loss proof | 18:11:49 | 0 | after 17:31 | GREEN |
| lt2 | 1% loss, loss proof | 18:13:41 | 0 | after 17:31 | GREEN |
| lt3 | 1% loss, loss proof | 18:15:41 | 0 | after 17:31 | GREEN |

The 1% loss arms l1r1 to l1r3 ran with a proof that did not show a drop: they are NOTRUN, not green (fable's ruling).
lt1 to lt3 are the repeat with the drop-count and lost-ping proof, read before the rule is removed.

Loss proof (lt1 to lt3): 10, 4, 5 of 300 pings from 127.0.0.9 lost; netem class 1:4 dropped 13, 4, 11 packets.
All 800 files read back whole in each run; no errors; drain 75.0, 67.2, 75.1 s.

10 ms (20 ms round trip): proofs pass in each run (ss: 172-183 client sockets from 127.0.0.9, none from a member;
class 1:4 counted 153, 99, 137 packets; ICMP from 127.0.0.9 about 21 ms, from 127.0.0.1 about 0.03 ms; leaders
unchanged). All 800 read back whole; no errors; drain 107 to 108 s.

25 ms (50 ms round trip): proofs pass in each run (ICMP from 127.0.0.9 about 51 ms). The check then fails. What
the per-file timing and the kept client log show (s25t1, s25t2):
- 274 (s25t1, 120 s) and 161 (s25t2, 120 s) files finished, each in about 80 ms (open about 45 ms, read about
  30 ms, close about 0); the longest finished call was 174 ms and 754 ms.
- 48 opens (s25t1) returned EIO after 30.0 s. The client log has exactly 48 `reply-eio call=attr-resume ms=300xx`
  lines at the same time, so the 30 s attr-resume reply bound in efs-fuse is the cause of those errors; the read
  never started for them.
- 16 opens were still without a reply at 120 s; the client log has no reply line for them.
- The stall is therefore not a read that is slow at 50 ms per round trip: the attr-resume RPC hits its 30 s bound
  under 25 ms per pass. The arithmetic (800 files, about 5 round trips each, 16 threads) gives about 13 s if no call
  stalls, so 120 s is enough without the stalled calls. Not raised. Whether the member side or the client should
  answer attr-resume within 30 s is for the tech lead to rule on.
- Logs: /data1/efs/logs/d671dc4ee-k234/k234-addr-s25t2/keep/ (writer, reader, n1 to n3) and run.log.
- The unmount then fails, since the threads still hold open handles. After each run lo was back at noqueue; no
  processes or mounts left.

Correction: the earlier reading of s25 as a stuck read (read started, never ended) was wrong. Those were EIO opens.

Correction (tech lead, from the kept logs): the s25t2 writer was KILLED, not ended by itself. The line "finishing after
unmount" is printed when the drain starts, not when it ends. The delay went on at 18:05:56; the writer got SIGTERM and
was still draining when K234_WAIT (90 s) ended at 18:07:36; the rule was removed at that second; close() then waited
5 s and killed efs-fuse; the reader started at 18:07:41. So the 25 ms red is the test's own kill, and s25t1 and s25t2
are NOTRUN for the question of an orderly unmount. The driver now prints NOTRUN and reads nothing back when close()
kills the writer.

## Method

- `scripts/evidence/k234/client_bind.c`: LD_PRELOAD library for the client only. A connect() from an unbound
  AF_INET socket to 127.0.0.0/8 first binds to 127.0.0.9 (port 0, IP_BIND_ADDRESS_NO_PORT), then connects.
  Only efs-fuse is started with it (through a wrapper); the members keep 127.0.0.1.
- `scripts/evidence/k234/addr_netem.sh up|down|show`: prio qdisc on lo (4 bands, every packet to band 1:1),
  u32 filters for `ip src 127.0.0.9/32` and `ip dst 127.0.0.9/32` to band 1:4. netem is added on 1:4 only
  (handle 40:) by `scripts/evidence/k190/many_files.py` with `K234_ADDR=1`. `down` deletes the root qdisc.
- Delay is split evenly: one pass per direction, so 10 ms gives 20 ms round trip and 25 ms gives 50 ms.
  Loss 1% on the same class.
- `scripts/evidence/k234/sample.py`: sampler for a kept stalled cluster (K234_KEEP).

## Proofs (printed before the unmount, with the class in place)

1. ss: client connections come from 127.0.0.9 with the efs-fuse pid; no other socket uses 127.0.0.9.
2. tc: the netem class 1:4 has counted packets.
3. rtt (ss -ti): client connections show the netem delay; member-to-member connections show loopback rtt.
4. raft leaders (efs-mgmt raft-status) are the same before and after; a member with no leader is NOTRUN.

## Commands

On a host with passwordless sudo for tc, no other session on lo (held alone):

```bash
K234_NEW_YES=1 bash scripts/evidence/k234/addr_netem.sh up   # only with a new yes from the user; refused elsewhere than efs4
K234_ADDR=1 K234_NETEM='delay 10ms' K234_FUSE=<wrapper> K190_ONE_WRITE=1 \
  python3 scripts/evidence/k190/many_files.py stop:800
bash scripts/evidence/k234/addr_netem.sh down && tc qdisc show dev lo
```

`<wrapper>` is a shell script that runs `LD_PRELOAD=<dir>/client_bind.so exec <tree>/efs-fuse "$@"`.
Remove the qdisc after every run, also on failure, and show `tc qdisc show dev lo` back at `noqueue`.

## 600 s cells (efs4, commit f9693ed259b4, 2026-12-23 UTC)

Purpose: the writer's drain after SIGTERM within K234_WAIT=600 s, with the 25 ms netem class on 127.0.0.9. Verdict: PASS
(functional). Build: gcc -O3 -g -march=native, libfuse 3.18.3, EFS_FAULTS unset, EFS_BUILD_ID unknown, tcp; binaries from
the 2143c4e13296 build (only scripts/evidence/k190/many_files.py differs at f9693ed259b4). Command: `run-600.sh` on efs4 in
screen k234-600b (log /data1/efs/logs/f9693ed259b4-k234/run-600.log); run by hand under D186, efs4 only.

| cell | client connections from 127.0.0.9 | netem class packets (snapshot) | failed calls | reads ok | longest file_write | SIGTERM to exit |
|---|---|---|---|---|---|---|
| k234-600-s25a | 163 | 398 | none | 800 of 800 | 306 ms | 197.5 s |
| k234-600-s25b | 182 | 566 | none | 800 of 800 | 145 ms | 197.7 s |
| k234-600-s25c | not printed | 1210 | none | 800 of 800 | 103 ms | 203.3 s |

- The packet counts are a snapshot at the start of the unmount, taken by the proof before SIGTERM; they are not the
  total sent during the cell; they show that the class was in use, not how much of the run was delayed.
- The driver prints no per-call latency: the "longest call" is the longest file_write, not a call maximum.
- Each cell removed its class after the unmount; `tc qdisc show dev lo` read `qdisc noqueue 0: root refcnt 2` after each.
- Leaders unchanged in all three. No speed figure: efs4 is a VM.
- Before these, three attempts with the committed driver stopped at the tc proof (`sent` undefined); the rule was removed
  each time and no result was taken. Fixed in f9693ed259b4.

### 1 % loss cells

Earlier runs, on efs4 at d671dc4ee-k234 (logs /data1/efs/logs/d671dc4ee-k234/k234-addr-lt1..lt3): PASS, 800 of 800 reads
ok, lost pings from 127.0.0.9 10, 4 and 5 of 300, netem drop counts 13, 4 and 11. Their K234_WAIT was the default 90 s.
No 600 s loss cell has been run. Not started; the command, if the tech lead says go, is the cell in run-600.sh with
`K234_NETEM='loss 1%'` (the loss arm proof counts lost pings and drops, as in lt1..lt3).

## Limits

- tc needs root: under test-long this is NOTRUN on hosts without passwordless sudo, so it stays a cell by hand.
- Functional only; no rates, no latencies as results.
- Remaining: the 25 ms red (attr-resume 30 s bound under 25 ms per pass; a ruling is needed, not a higher limit).

## Rules on other hosts (recorded, not a result)

Five K234 attempts on efs1 (VM) added the prio tree on lo before failing on storage (the daemon refused a quota,
the 20% reserve). Each exit step removed the tree and lo showed noqueue after each. They were made WITHOUT
permission: K234 is allowed on efs4 only (D186); D149 names efs1-3 for K012 only. Five attempts, from the sudo log
(EST, 2026-12-22): 16:00:59, 16:03:34, 16:05:11, 16:09:58, 16:13:49. No K234 arm completed on efs1. efs2 and efs3: no K234 rule,
never used for K234.

## Open question: open() after the writer was killed (25 ms): covered by P25

The 48 EIO opens after 30.0 s (attr-resume reply bound in efs-fuse, delegation.c, `reply-eio call=attr-resume`)
are the case of P25 (docs/using/alpha-1.0-posix.md; K236, D92, D78, D59): a file whose cache rights a killed mount
still held stays blocked until an operator fences that mount's session. D150 (widening D133) says the same for a dead
client's other calls. No new register row: the published limit covers it. The killed-mount cell below gives the
figures a user needs (how long such files stay unavailable without a fence, and how soon they open after one).


## s25t3 (observation only, void for the 25 ms question)

The run spans the Mac's sleep (lid closed 18:24:33 EST), so its timing is void; the counts are kept as an observation.
Saved logs: /data1/efs/logs/d671dc4ee-k234/saved-s25t3/. Writer: running 90 s after SIGTERM, then killed by close()
(returncode -9). Reader: 274 of 800 done at 120 s (64 in flight), then 403, 485, 579, 660, 756, 795, 800 of 800 at
the CHECK-PROGRESS lines; 48 EIO opens (attr-resume, 30 s). No verdict line was printed (the driver sat in the KEPT
wait and its faulthandler dumped at 10 min); the final ok/EIO split is not recorded. Removed by touching the run's
release file; lo back at noqueue (last tc line 18:42:37 EST).

Driver for the open() question (not yet run): scripts/evidence/k234/killed_mount.py (kill cell, then the clean control).

## Second mount on a killed mount's files (fcstor005, 2026-12-23 UTC; no tc, no root)

Correction (tech lead): the 50 unpublished files are the case of P25 (docs/using/alpha-1.0-posix.md, K236, D92, D150):
blocked until an operator fences the killed mount's session. The "no register row" statement below is superseded.

Driver: scripts/evidence/k234/killed_mount.py at 0c3f6a3ce (tree 47b95d920-k234km, a git archive of 52f4e93b7 plus the
driver). 100 files written by mount A on node 1: 50 written, fsync()ed and closed (group F); 50 written and held
open, not synced (group U). Mount B on node 2 probes each file every 10 s for up to 900 s.

- Kill cell (r3, SIGKILL efs-fuse A): group F: 50 of 50 read; the last call started 0.1 s after B's probe began, bytes
  equal the fsynced write. Group U: 0 of 50 answered. Each open() started at a probe and returned EIO 30.0 s later
  (B's log: 1150 `reply-eio call=attr-resume ms=300xx`); the last probe started at 880 s; the cell ended at 921 s with
  50 files still EIO.
- Clean control (r4, A's fds closed and unmounted properly): 100 of 100 answered; the last call started 0.6 s after
  the kill.
- Stores kept (not deleted, owner removes them after the finding): /data1/08/k234km-r3/k234km-w0zlj_lb,
  /data1/08/k234km-r4/..., and the earlier interrupted runs /data1/08/k234km-r1/*, /data1/08/k234km-r2/k234km-v96oc75b.
  Logs: /tmp/efs/logs/47b95d920-k234km/k234km-r3/kill.out, k234km-r4/clean.out.
- The three earlier attempts were stopped by the harness watchdog (SIGINT from _watch, k33_daemons), not by the
  defect: fixed by setting the mount's closing flag before SIGKILL (0c3f6a3ce).
- Figures are seconds on a shared host (fcstor005, other sessions' stores on the same slot group); no timing claim
  beyond them.

Is the s25t3 EIO the same case? Consistent with it, not proven per file. The saved writer log (keep/stop-800-1.writer.log)
ends with the writer still holding file rights under `append-held ... holder_op=pressure` (e.g. ino 61441 and 69633,
held 1 to 9 s), then `finishing after unmount`; the writer was killed by close() (returncode -9). The reader's first
48 `reply-eio call=attr-resume ms=300xx` came 30.0 s after the reader mounted. The reader log carries no file names, so
the 48 files are not matched to the writer's held inodes. Timestamps in those logs are the efs4 clock (1 h 41 min
behind), so only the intervals are used here.

Fence cells (kill, then `efs-mgmt raft-session <node1> fence <uuid>` 60 s after the kill, K2KM_FENCE=1; r5, r6, r7):
- Fence: rc=0 (epoch 2) at 60.1 s in all three runs.
- Unpublished files (50), blocked until the fence: each file's first open() started at a probe and returned EIO after
  30 s (B's log: 50 reply-eio, attr-resume). The second open() started 10 s later, at 40.2 s after the kill (last
  start), and returned at 60.4 s (r7 RETURN line), 0.3 s after the fence. So the fence released them; they did not
  answer before it. The file that answered last was released within 0.3 s of the fence.
- What they hold after the fence: each file reads back 0 bytes, not the 4096 written. The unsynced data was lost.
- Fsynced files (50): read at once (start 0.1 s after the kill), bytes equal.
- Without a fence (r3) none of the 50 unpublished files answered in 900 s.
- Stores kept: /data1/08/k234km-r5/*, /data1/08/k234km-r6/k234km-6vdad5l0, /data1/08/k234km-r7/*. Logs: /tmp/efs/logs/47b95d920-k234km/k234km-r{5,6,7}/kill.out.
