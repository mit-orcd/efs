# 4 hour TCP endurance soak rehearsal on amd (Nov 27)

**Verdict: FAIL** on `ced200c52d06551e1ecadcca0118b174cb54e2d4`. The only
failed check is the RSS memory plateau at the end of the run (18 of 97
assessed windows above 5 %). Every scheduled event ran and all 17 read-back
verifies passed. The 15 minute TCP rehearsal before it passed. The RDMA probe
over soft RoCE is in [its own section](#rdma-over-soft-roce-rxe0).

**Second, diagnostic run** (`0b2c6c583`, [result](#second-run-result)): the same
rule FAILs again (10 of 105 windows). Read by the rules fixed before it started,
the result is **Neither**: neither a leak nor a faulty rule is shown.

- **Purpose / gate:** early run of the Stage 2 candidate soak, run SK of the
  [candidate run plan](candidate-run-plan-20261124.md) (decision D60, question
  4), to find soak-only failures before the freeze. It is a rehearsal: it
  qualifies no candidate and changes no row.
- **Source:** `ced200c52d06551e1ecadcca0118b174cb54e2d4` (devel at the start of
  the task), no product, test or harness change. Copied with `git archive`.
- **Branch:** `claude/s8-soak-rehearsal-amd-9558e9`: this page and
  [`scripts/evidence/s8/`](../../../scripts/evidence/s8/). Not merged, not pushed.

## Environment

- `amd` (hostname `amd-395`): 32 CPUs, 119 GB RAM, kernel 7.0.0-43-generic,
  gcc 15.2.0, Python 3.14.4, libfuse 3.18.2, rdma-core 61.0, ext4 on NVMe with
  461 GB free. `ulimit -n` 1024.
- One physical host, loopback. Seven fault-build members (`tests/faults/efsd`;
  five formed, members 6 and 7 added), two FUSE mounts, `O_DIRECT` member
  stores, packing built in, 8 GiB quota per member, 512 files.
- Source, stores, mounts and `TMPDIR` under `$HOME/efs-s8`. At every preflight
  no `efsd`, no EFS mount and no listener on the soak's ports existed.

### Deviation: ports

The task assigned private ports 18600–18699. `scripts/soak.py` accepts a port
base only in 19000–19993, so the runs used the default base 19820 (members on
127.0.0.1:19820–19826). Nothing bound 17432–17435, and the open files of the
member processes (checked during the 15 minute run) were all under `~/efs-s8`.

## Build

`make -j32` finished with rc 0 in 17 s (built 2026-11-27T04:00:48Z).

| Binary | sha256 |
| --- | --- |
| `efsd` | `7afbb72f7fe6c31828ff65728a599948efa631c9e1cfcae185fb4c98c740e19e` |
| `tests/faults/efsd` (the soak daemon) | `2085888aea708721c518f53e194f7326c9f611982094bfb427769241d51d1b8f` |
| `efs-fuse` | `dc454ddc305995cb243f27cc69681041b6efcf724a54d7eb0232ce644ff93e25` |
| `efs-mgmt` | `a50163b1311cf24469b936bf1fafb31b45690a423283ec0f74931699e387886a` |
| `efs-bench` | `6c1b5f10ebf7f672ecca07b291d8385d0b9f1147284e7311de71bdc0aa0daf46` |

### gcc 15.2 warnings

The build log has 19 `warning:` lines. None was changed. No build of an older
commit was compared; "not from today's merges" rests on `git blame` dates of
the product lines. The three flow warnings were read and look like false
positives.

| Place | Warning | Note |
| --- | --- | --- |
| `include/efs/kv.h:78` via `src/meta/txn.c` `efs_txn_decide_parts` | maybe-uninitialized `klen`/`vlen` | the item is filled whenever it is used (Nov 13 line) |
| `src/common/record_decode.c:102` | stringop-overflow | count is bounded by the array size (Oct 27) |
| `src/server/reclaim.c:565` (4 lines, test build) | maybe-uninitialized `pick` | written before use (Oct 18) |
| `src/mgmt/efs_mgmt.c:3621` | discards const (`strchr`) | Oct 30 |
| `src/server/put_upload.c:182` (2 lines) | unused `put_rd64` | Oct 23 |
| `src/server/raft_host.c:7948` | unused `fgets` result | Oct 14 |
| `src/server/server_internal.h:745` | address always true (fault build) | Oct 24 |
| `tests/test_kv_compact_manifest_view.c:1`, `test_kv_lsm_concurrent.c:164`, `test_kv_snap_import.c:680,731,732`, `test_meta_apply.c:7061`, `test_txn.c:1235` | redefinition, unused result, pointer sign, sign compare | tests only |

## Commands

Scripts:
[`run.sh`](../../../scripts/evidence/s8/run.sh),
[`sample.sh`](../../../scripts/evidence/s8/sample.sh),
[`rdma_tests.sh`](../../../scripts/evidence/s8/rdma_tests.sh).

Prerequisites on the host: gcc, libfuse3 and rdma-core development files,
Python 3, `screen`, and `~/bin/edelete` (a passing soak removes its work tree
with it). From a checkout of the tested commit:

```
git archive HEAD | ssh amd 'mkdir -p ~/efs-s8/src && tar -x -C ~/efs-s8/src'
ssh amd 'mkdir -p ~/efs-artifacts/s8-20261127'
scp scripts/evidence/s8/{run,sample,rdma_tests}.sh amd:efs-artifacts/s8-20261127/
```

On the host:

```
SHA=ced200c52d06551e1ecadcca0118b174cb54e2d4
cd ~/efs-s8/src && make -j32 EFS_GIT_ID=ced200c52d06 \
  EFS_GIT_DESCRIBE=v0.3.2-pre-alpha-5173-gced200c52 \
  EFS_GIT_BRANCH=claude/s8-soak-rehearsal-amd-9558e9 all tests/faults/efsd
A=~/efs-artifacts/s8-20261127
screen -dmS s8-run15 bash $A/run.sh run15 $SHA 60 --seconds 900 --profile rehearsal
screen -dmS s8-run4h bash $A/run.sh run4h $SHA 300 --hours 4 --profile endurance
bash $A/rdma_tests.sh ~/efs-s8/src $A/rdma-tests rxe0
screen -dmS s8-rdma bash $A/run.sh run15rdma $SHA 60 --seconds 900 \
  --profile rehearsal --transport rdma --rdma-dev rxe0 --rdma-ip 10.0.0.206
```

Each run starts only after the one before it has ended. `run.sh NAME SHA
INTERVAL args` records a preflight (refusing a running `efsd` or a taken
port), runs `python3 scripts/soak.py --work ~/efs-s8/NAME/w --out
$A/NAME/out --source SHA args`, and starts the read-only sampler `sample.sh`
every `INTERVAL` seconds. The soak's defaults apply: seed 12345, 256 slots per
mount (512 files), pace 0.1 s, a verify every 900 s, 5 s down time, one member
down at a time; limits: workload I/O 60 s, metadata 10 s, churn 180 s,
recovery 300 s.
Cleanup afterwards: check `pgrep -a efsd` and `/proc/mounts`, then
`rm -rf ~/efs-s8`.

## 15 minute TCP run: PASS

04:01:59Z–04:19:58Z, 1079 s, 512 files, 9 of 9 events (five clean stops,
SIGKILL of member 5, client crash with revocation in 0.031 s, adds of members 6
and 7), final verifies exact (1076 appends, 8603 acknowledged fsyncs). RSS is
NOTRUN by design in the rehearsal profile.

## 4 hour TCP run: FAIL

04:20:15Z–08:23:17Z (14581 s inside the harness, rc 1). Load ran from about
04:21:19Z for 14400 s.

### What ran and passed

| Check | Result |
| --- | --- |
| Scheduled events | 33 of 33 |
| Clean member stops (every 600 s, order 5,3,2,1,4) | 23; each event 5.2–8.1 s including the 5 s down time |
| Member SIGKILL | 4: member 5 at 3480 s (7.1 s), 3 at 7080 s (9.3 s), 2 at 10680 s (9.5 s), 1 at 14280 s (8.8 s) |
| Client crash and restart | 4 at 3540, 7140, 10740, 14340 s; old session revoked in 0.040–0.103 s |
| Members added | 6 at 4500 s and 7 at 8100 s, 1.3 s each |
| Verifies on both mounts | 15 periodic, 1 final, 1 after remount: 512 files exact, final append count 14509 |
| Workload operations | 92444 overwrites, 23110 truncates, 14509 appends, 512 creates, 116066 metadata checks: all rc 0 |
| Slowest workload operation | append 1.72 s, metadata 1.35 s, truncate 1.40 s |
| Orderly member shutdowns | 30 of 30 rc 0 |

25 `efs-mgmt status` / `sync-status` calls returned non-zero, all while a churn
event had a member down or recovering.

### The failed check: RSS plateau

`soak.py` asserts that no assessed window fails the rule in
`scripts/rss_plateau.py`: 120 s warm-up, at least 360 s of uninterrupted load,
and growth over the last third at most 5 % of the window's peak. Of 335
(window, process) rows, 238 were too short to assess, 79 passed and **18
failed**. Every role also had at least one passing window; no role was missing.

| Role | Failed / passed | Failed growth % (peak KiB, growth KiB) |
| --- | --- | --- |
| member 1 | 3 / 9 | 5.6 (44064, 2464), 9.0 (37880, 3416), 6.1 (41064, 2508) |
| member 2 | 3 / 9 | 6.0 (52380, 3140), 6.7 (60300, 4044), 8.5 (50748, 4300) |
| member 3 | 2 / 10 | 6.4 (42236, 2696), 7.7 (59804, 4604) |
| member 4 | 2 / 10 | 8.7 (27548, 2384), 9.4 (36672, 3456) |
| member 5 | 4 / 8 | 6.2 (23316, 1448), 11.3 (21988, 2484), 17.5 (24848, 4344), 7.1 (19216, 1364) |
| member 6 | 2 / 6 | 14.5 (20752, 3016), 5.02 (21360, 1072) |
| member 7 | 1 / 4 | 6.8 (20908, 1432) |
| client 0 | 1 / 11 | 5.8 (91204, 5264) |
| client 1 | 0 / 12 | |

The failing growth is 1.0–5.1 MiB on processes whose window peak is 19–89 MiB.
The [10 s per-process samples](#rule-or-leak-the-saved-samples-by-instance-k183)
give the reading by instance; they replace this page's first reading from the
300 s sampler. The [batch S soak](batch-s-soak-20261109.md) (another harness,
four hosts) saw 12 windows of 5.3–14.7 % fail a 5 % last-third rule and reported
them without gating on them; `soak.py` gates on them. My judgment: with this
rule and workload, a candidate 4 hour soak is likely to fail the same way.

### Peak memory and disk per member

Memory is the kernel's `VmHWM` as of each process's last sample (300 s apart),
so a later spike can be missing. Disk is `du` of the member's store.

| Process | Peak VmHWM MiB | Largest sampled RSS MiB | Store peak / at end MiB | `raft.log` at end, bytes |
| --- | --- | --- | --- | --- |
| member 1 | 117.5 | 44.0 | 1005 / 977 | 950009856 |
| member 2 | 139.6 | 57.7 | 1769 / 1759 | 1733296128 |
| member 3 | 140.0 | 75.2 | 1768 / 1759 | 1733296128 |
| member 4 | 117.3 | 40.6 | 906 / 886 | 784334848 |
| member 5 | 23.9 | 23.1 | 97 / 54 | 8 |
| member 6 | 24.4 | 24.4 | 79 / 48 | 8 |
| member 7 | 23.8 | 23.8 | 75 / 45 | 8 |
| mount 0 | 192.1 | 190.3 | | |
| mount 1 | 185.3 | 183.9 | | |

Host free space fell by about 6.8 GiB; the highest sampled load was 4.9.

On members 1–4 the first instances reached 40–60 MiB `VmHWM`; the highest
(117–140 MiB) belong to instances started 06:25–06:55Z, far above their sampled
RSS. Members 5–7, with an empty Raft log, stayed at 18–25 MiB. The 10 s samples
show that the high values are restart spikes: every sample above 70 MiB lies
within 60 s of its instance's first sample. A spike that grows with `raft.log` would fit; that link is a
correlation only.

### Findings that did not fail the run

1. **The metadata members' stores grew through the whole run**, almost all of
   it Raft log: members 1–4 were larger at every 30 minute sample (about
   400 MiB per hour on members 2 and 3), and `raft.log` is 84–94 % of each of
   those stores at the end. Group 0 snapshotted at 06:58:52Z and group 2 at 07:27:57Z;
   no `raft-log: rotate` line appears (it is logged for a failed rotation or
   one over 20 ms). This matches the documented thresholds (a 512 MiB per-group
   snapshot trigger, a retained window, physical rotation only at three times
   the live size) described in the
   [growth investigation](raft-log-growth-investigation-20261113.md). It is
   not shown to be a leak, and four hours do not reach a steady size. The soak
   has no store-size check.
2. **`report-receipt ... rc=-13 outcome=unknown`** (busy): 194 lines on the
   members from the first seconds on. All 380 client `fsync-split` lines have
   rc 0 and no workload operation failed. Cause not investigated.
3. **Client `report rec ... rejected unowned staging observation (putid
   miss)`:** 225 lines across the mounts, spread evenly over the run. The
   15 minute TCP run had 14, about the same rate. No operation failed. Not
   investigated.
4. Small counters left unexplained: `gc-health reap_errors` up to 5 (member 1),
   and `iostats` GET `errors` of about 5–10 % of GET operations at the end
   (present before the first churn event).
5. Expected under churn and seen: transactions aborted after a coordinator lost
   its group (3801 lines, all rc 0), `recovery uncertain` after each SIGKILL,
   degraded stripe marks and later rebuilds, heartbeat down marks.

### Known rows

| Row | Result in this run |
| --- | --- |
| [K106](../k/K106.md) halted member | not seen: no halt, `put-window` or `report-slot-timeout` line |
| [K170](../k/K170.md) write `ENOMEM` | not seen: every workload operation rc 0, no admission or `ENOMEM` line |
| [K171](../k/K171.md) `close()` `EIO` | not seen: every workload operation rc 0, no flush deadline line |
| [K172](../k/K172.md) write `EAGAIN` | not seen: no `write-admission-fail` line |
| [K173](../k/K173.md) d4-progress drain | not exercised: it belongs to a qualify gate, not the soak |

Absence is limited to this workload and the default log lines.

## RDMA over soft RoCE (rxe0)

**EFS's RDMA transport starts over `rxe0` and the 15 minute soak passed.**
`rxe0` is soft RoCE on the host's Wi-Fi interface (address 10.0.0.206, active
MTU 1024). All members and mounts are on one host. Timing over soft RoCE is not
comparable to RDMA hardware, and this says nothing about hardware.

- **Device tests** ([`rdma_tests.sh`](../../../scripts/evidence/s8/rdma_tests.sh),
  each under 30 s): 22 of 22 rc 0: `test_rdma_xprt`; `test_rdma_segmented`
  `normal`, `interrupt`, `tcp-violation`, `deadline`, `burst`, `burst-asym`,
  `churn`; `test_declaration_gate` (TCP and RDMA frame paths); the eleven
  `tests/test_rdma_*.py` (reply_budget, progress_ready, arena, gid,
  setup_reentry, handler_alignment, handoff, registry_probe, trace, memcheck,
  fork_poller); `test_transport_select.py`; `test_qualify_rdma_live.py` (it
  states that its hardware runs are NOTRUN there). No test reported itself
  NOTRUN. Expected `RDMA send ... FAILED` lines appear in the interrupt,
  deadline and churn cases, which pass.
- **15 minute soak**, 08:29:47Z–08:47:46Z, `--transport rdma --rdma-dev rxe0
  --rdma-ip 10.0.0.206`: PASS, 1080 s, 9 of 9 events (five clean stops, member
  SIGKILL, client crash with revocation in 0.040 s, two adds), 512 files and
  1084 appends exact at both final verifies. RSS NOTRUN (rehearsal profile).
  The four non-zero commands are status calls (three `status-n1`, one
  `sync-status-n5`).
- **Start-line proof:** `out/transport.txt` has `transport rdma: rdma on rxe0
  (TCP carries setup)` for members 1–7 (and every restart) and for each mount
  instance (`mnt-0`, `mnt-1`, the restarted `mnt-0-r6`, both final mounts).
- All 3895 `RDMA counters` lines show `violations=0` and `post_setup_tcp=0/0`.
  44 of them have non-zero `stalls` (up to 9729); not investigated.
  No `FAILED` line and no halt, `ENOMEM`, `EAGAIN` or admission signature in
  the soak logs.
- As in the TCP runs, the members listen on 127.0.0.1:19820–19826 (TCP setup);
  `--rdma-ip` selects the RoCE address.
- The kernel took the `rxe0` port down and up three times during the soak
  (08:34:28Z, 08:35:02Z, 08:40:10Z, each back within about a second; the one
  checked coincides with the Wi-Fi interface moving to another access point).
  The soak passed anyway. Whether any RoCE traffic crosses the radio when both
  ends are local was not verified.
- Peak `VmHWM` (sampled every 60 s): members 49–127 MiB, mounts up to 176 MiB.
- **Not run:** `tests/live/rdma_*.py`, which need installed clusters under
  `/data1` on port 17432 (both off limits here); a 4 hour RDMA soak.

## Rule or leak: the saved samples by instance (K183)

Added Nov 27 from the saved 4 hour run; no new run, no host. **Result: the run
neither shows nor excludes a leak on members 1–5, and the per-window rule
cannot decide it. Short-term memory movement follows the thread count; that
does not account for all the growth.** An instance is one process from start to end. Reproduce with
[`analyze.py`](../../../scripts/evidence/s8/analyze.py):

```bash
python3 scripts/evidence/s8/analyze.py /Users/mike/efs-artifacts/s8-20261127/run4h/out
```

### What the rule measures

- **Window:** one uninterrupted load interval (from load start, a churn event's
  end or a verify's end to the next verify or churn start), judged per process.
  `soak.py` reads `VmRSS` every 10 s.
- **Warm-up:** the first 120 s of each *window* are dropped, whatever the
  process's age. The rest needs at least 360 s, else NOTRUN.
- **Last third:** the last third of the remaining samples. Growth is its **last
  sample minus its first sample**, divided by the window's largest sample. FAIL
  above 5 %. A fall never fails.
- **The file's header says least-squares fit. That is `evaluate()`, which the
  soak does not call.** `758dd144c` (Oct 25) moved `evaluate()` to a fit because
  "an end sample decided the verdict either way". `assess_points()` came with
  `18d98c071` the same day on a branch without that commit and uses the two end
  samples; the merge `358ebc378` kept both.
- **5 %:** first appears as the `--slope-pct` default in `ff080b688` ("WIP:
  rss_plateau.py"), was adopted for the D4 load in `4190ad0cb`, and was carried
  "unchanged" into the soak rule. I found no measurement or decision that
  derives it (searched `docs/status/`, including `decisions.md`).
- **Pages:** [Task D](../2026-10/task-d-20261025.md) set the 120 s warm-up and
  360 s minimum for this soak. On Oct 26 the
  [K43 page](../2026-10/k43-coordinator-kill-20261026.md) already recorded two
  one-hour soaks failing this same check (5.3–11.6 %), with its base run passing
  at +5.0 %.

### The 18 failing windows

Age is minutes since the instance's first sample. "Later" is the rule's growth
percent in the same instance's later windows.

| Window | Role | Started by | Age | Peak MiB | Growth MiB / % | Fitted % | Later |
| --- | --- | --- | ---: | ---: | --- | ---: | --- |
| 000 | member 2 | formation | 0 | 51.2 | 3.1 / 6.0 | 7.6 | +0.7 |
| 000 | member 3 | formation | 0 | 41.2 | 2.6 / 6.4 | 7.2 | none |
| 000 | member 4 | formation | 0 | 26.9 | 2.3 / 8.7 | 7.4 | −1.5, +2.6 |
| 000 | client 0 | mount | 0 | 89.1 | 5.1 / 5.8 | 4.6 | 0.0, 0.0 |
| 005 | member 1 | formation | 31 | 43.0 | 2.4 / 5.6 | −0.2 | none |
| 005 | member 5 | restart | 21 | 22.8 | 1.4 / 6.2 | 1.5 | none |
| 012 | member 2 | restart | 31 | 58.9 | 3.9 / 6.7 | 0.7 | none |
| 012 | member 1 | restart | 21 | 37.0 | 3.3 / 9.0 | 1.6 | +6.1 (next row) |
| 016 | member 1 | restart | 40 | 40.1 | 2.4 / 6.1 | −1.6 | none |
| 016 | member 4 | restart | 30 | 35.8 | 3.4 / 9.4 | 4.3 | +2.3 |
| 012 | member 5 | restart | 1 | 21.5 | 2.4 / 11.3 | 3.7 | +17.5 (next row), −5.9 |
| 016 | member 5 | restart | 20 | 24.3 | 4.2 / 17.5 | 6.2 | −5.9 |
| 016 | member 3 | restart | 10 | 58.4 | 4.5 / 7.7 | 4.9 | −1.5 |
| 016 | member 6 | addition | 5 | 20.3 | 2.9 / 14.5 | 5.4 | +5.0 (next row), then −6.1 to +1.7 |
| 018 | member 6 | addition | 16 | 20.9 | 1.0 / 5.0 | 8.2 | −6.1 to +1.7 |
| 016 | member 2 | restart | 0 | 49.6 | 4.2 / 8.5 | 2.1 | −4.6, −3.4 |
| 029 | member 7 | addition | 5 | 20.4 | 1.4 / 6.8 | 3.2 | −0.4 to +3.3 |
| 043 | member 5 | restart | 1 | 18.8 | 1.3 / 7.1 | 1.9 | none |

### What the figures say

1. **A longer warm-up does not explain it.** By age at window start: 7 failing
   windows at most 2 minutes, 4 between 2 and 20, 7 at 20 minutes or more.
   Restart spikes end inside the 120 s warm-up. Of the 15 instances with a
   failure, 9 passed their last assessed window.
2. **The rule's threshold is inside the sample noise.** Over the samples the rule
   reads in assessed member windows, each instance's 95th percentile change
   between two 10 s samples is 1.4–5.7 MiB, while 5 % of a window's peak is
   0.9–3.1 MiB; the first reaches the second in 72 of 73 windows. 18 windows are
   above +5 % and 6 are below −5 %: it moves both ways, with an upward lean.
3. **The rule is also blind to slow growth.** Over its last third (median
   131 s), 5 % of peak is a rate of 23–85 MiB/h on a member (median 48) and
   98–262 MiB/h on a mount (median 228).
4. **Changing the estimator alone does not pass this run.** Of the same 97
   windows:

   | Measure of last-third growth | Above +5 % | Below −5 % |
   | --- | ---: | ---: |
   | rule: last sample − first sample | 18 | 6 |
   | least-squares fit × span | 6 | 1 |
   | median of last third − median of middle third | 3 | 1 |

5. **Growth inside an instance is real on members 1–5 and not fully
   attributed.**
   From the first to the last 10 minute median, instances of 40 minutes or more:

   | Role | Growth MiB/h | Longest instance, min |
   | --- | --- | ---: |
   | member 1 | 8–20 | 50 |
   | member 2 | 4–19 | 50 |
   | member 3 | 12–24 | 50 |
   | member 4 | 5–22 | 50 |
   | member 5 (no Raft group) | 4–8 | 50 |
   | member 6 (added, no Raft group) | 2.3 | 167 |
   | member 7 (added, no Raft group) | 3.6 | 107 |

   No instance of members 1–5 lived longer than 50 minutes, because the schedule
   restarts one of them every 10. Whether they level off after that is not
   known.
6. **Part of the member 1–4 growth coincides with gaining Raft leadership.** Over
   13 logged gains the median 5 minute memory change was +6.7 MiB; over 112
   other moments it was +0.7 MiB. In the 5 minutes after a gain the log starts
   showing leader-only work: `gc-pass` (0.2 to 141.8 lines per 5 minutes),
   `packer:` passes (0 to 128) and segment-rebuild audits. A correlation: the
   "became leader" lines are rate-limited, and no heap was inspected.
7. **The long-lived instances slow down but still rise.** 30 minute medians from
   age 60 minutes: client 0 189.1, 189.6; client 1 183.1, 183.8; member 6 21.9,
   22.9, 23.5.
8. **Successive instances do not climb with cluster age by much.** At 35–45
   minutes of age, the last instance minus the median of the earlier ones is
   −4.2 to +3.4 MiB for members 1–5 and both mounts, while the stores of members
   1–4 kept growing, to 0.9–1.8 GB. This cannot see a leak inside one process,
   which starts again at every restart.

### What the members were doing while they grew

For the 23 member instances that lived 40 minutes or more (thread and descriptor
counts come from the 300 s sampler, so each instance has few points):

- **Threads:** between consecutive 300 s samples, the change in memory follows
  the change in thread count: r = +0.82 on members 1–4 (148 changes, 0.23 MiB
  per thread) and +0.86 on members 5–7 (87 changes, 0.17 MiB per thread). Within
  an instance the median correlation of the two series is +0.92 (+0.34 to
  +0.99). Open descriptors rise with the threads in the same samples. The
  [Oct 25 study](../2026-10/efsd-rss-plateau-20261025.md) measured about
  0.15 MiB per connection thread.
- **Threads are not all of it:** one member 5 instance went from 55 to 38 threads
  between its first and last sample while its memory rose from 19 to 23 MiB, and
  member 6 started and ended at 51 threads while it rose from 18 to 23 MiB.
  Whether the thread count has a high-water on these members was not tested.
- **Memtable: no relation.** Correlation of memory with `kv-obs` `mt_bytes` per
  minute is −0.13 to +0.26. The count of L1 tables moved with memory mainly while
  a store filled from empty and was constant in most later instances.
- **Packer and GC:** packer pass and `gc-pass` lines appear after a leadership
  gain and almost never before it, so they give nothing to compare follower
  growth with. Their figures describe the group's state, not the process; I did
  not correlate them with memory. Snapshots happened only twice (06:58:52Z,
  07:27:57Z).
- **Members 5–7** log fragment I/O statistics, GC health, heartbeats and
  membership or start-up lines, with no Raft, key-value or packer activity.

### Memory series by instance

`VmRSS` medians of consecutive 10 minute blocks of age, MiB, for every instance
that lived at least 10 minutes (the last partial block is left out). "At" is the
instance's start in minutes from the first sample.

| Role | Started by | At | 10 minute medians |
| --- | --- | ---: | --- |
| member 1 | start | 0 | 32.6 35.0 37.1 40.0 |
| member 1 | restart | 40 | 31.6 33.2 34.8 35.8 37.2 |
| member 1 | restart | 90 | 30.9 32.0 33.7 40.5 43.0 |
| member 1 | restart | 140 | 30.1 32.3 34.0 35.5 43.3 |
| member 1 | restart | 190 | 30.8 33.9 34.7 40.9 |
| member 2 | start | 0 | 46.6 49.8 52.6 |
| member 2 | restart | 30 | 45.9 53.5 53.1 54.4 56.0 |
| member 2 | restart | 80 | 46.6 47.4 47.0 48.4 49.1 |
| member 2 | restart | 130 | 45.3 48.5 52.2 53.5 |
| member 2 | restart | 180 | 44.2 47.1 52.6 53.1 57.0 |
| member 2 | restart | 230 | 46.0 |
| member 3 | start | 0 | 37.4 40.7 |
| member 3 | restart | 20 | 43.8 45.2 46.3 50.1 51.8 |
| member 3 | restart | 70 | 42.6 54.8 54.3 54.6 |
| member 3 | restart | 120 | 43.0 44.5 55.5 53.7 54.9 |
| member 3 | restart | 170 | 41.2 44.2 55.8 56.0 56.0 |
| member 3 | restart | 220 | 42.1 44.6 |
| member 4 | start | 0 | 24.2 26.4 29.4 35.5 35.0 |
| member 4 | restart | 50 | 30.0 30.4 31.7 33.3 33.3 |
| member 4 | restart | 100 | 27.3 30.0 35.2 36.0 37.8 |
| member 4 | restart | 150 | 29.9 29.9 31.5 39.5 37.6 |
| member 4 | restart | 200 | 29.4 31.4 31.8 40.4 |
| member 5 | start | 0 | 18.3 |
| member 5 | restart | 10 | 18.1 20.2 21.5 22.2 |
| member 5 | restart | 60 | 19.1 20.9 22.5 22.2 23.1 |
| member 5 | restart | 110 | 19.1 19.4 20.6 21.3 21.9 |
| member 5 | restart | 160 | 18.1 19.2 19.4 20.4 21.2 |
| member 5 | restart | 210 | 17.2 18.9 19.4 |
| member 6 | addition | 75 | 17.7 18.2 19.3 19.5 20.1 21.3 21.4 22.0 22.7 22.8 22.5 23.1 23.5 23.4 23.6 23.4 |
| member 7 | addition | 135 | 17.0 18.2 19.8 20.3 20.9 21.3 21.9 22.5 22.7 22.4 |
| client 0 | start | 0 | 82.1 89.5 171.7 183.6 183.8 |
| client 0 | restart | 59 | 163.5 163.9 170.5 170.7 172.4 188.7 189.0 189.1 189.3 189.5 189.6 189.8 |
| client 0 | restart | 179 | 164.3 164.6 170.5 170.9 173.1 190.2 |
| client 1 | start | 0 | 86.5 87.5 169.7 176.9 177.4 177.5 177.7 177.9 178.1 178.3 178.4 |
| client 1 | restart | 119 | 164.2 164.6 175.7 175.9 176.1 181.0 182.8 183.1 183.2 183.5 183.8 183.9 |

### Raft log: when the size can become steady

All members that host a Raft group host group 0, group 2 or both. Rates assume
the average of this run stays constant; churn effects are ignored.

| File | Groups | `raft.log` rate | First snapshot (time observed, size from the rate) | First rotation (computed) | Size before it |
| --- | --- | --- | --- | --- | --- |
| member 1 | 0 | 235 MB/h | 2 h 39 min, 620 MB | 7.9–10.6 h | 1.9–2.5 GB |
| member 4 | 2 | 194 MB/h | 3 h 08 min, 606 MB | 9.4–12.5 h | 1.8–2.4 GB |
| members 2, 3 | 0 and 2 | 428 MB/h | both of the above | about 10.6 h | about 4.5 GB |

A group snapshots every 512 MiB of new command bytes. The first snapshot drops
nothing. The second (about 5.3 h and 6.3 h) trims the logical window but leaves
the file at twice the live size, below the 3:1 rotation ratio. In the
[store experiment](raft-log-growth-investigation-20261113.md) the third
snapshot's file was 16 bytes short of three times live; the fourth rotated and
the file settled at twice live. Hence the ranges. A repeating size needs at
least a second rotation, later than about 13 h. **A 4 hour soak sees one
snapshot per group and no rotation, so it cannot judge store growth.** These
times are computed, not measured.

### Proposed criterion (for the soak's owner; no soak file was edited)

This replaces the 2 MiB per 30 minute block rule proposed earlier the same day.
[`slopes.py`](../../../scripts/evidence/s8/slopes.py) implements it:

```bash
python3 scripts/evidence/s8/slopes.py /Users/mike/efs-artifacts/s8-20261127/run4h/out
```

**W, window check (gross leaks; replaces the two-sample growth).** Same windows
and 120 s warm-up as now. Fit `VmRSS` over *all* remaining samples by least
squares. The threshold is three standard errors of a slope under measured noise:
`3 × σ × sqrt((1+ρ)/(1−ρ)) × 3600 / sqrt(Σ(t−t̄)²)` MiB/h, with σ = 1.4 MiB
(median residual about the fitted line in member 1–4 windows; members 5–7: 0.81;
mounts: 0.01) and ρ = 0.4 (median lag-1 correlation of the residuals). That is
23–31 MiB/h for these 400–480 s windows; Gaussian noise would exceed it about
once in 700 windows. **FAIL when two consecutive judged windows of one instance
exceed it.** One formula serves all roles, so it is coarse for mounts.

**H, long-horizon check (slow leaks).** For each instance with at least 11
complete 5 minute blocks after age 60 minutes: fit the block medians, with a 95 %
interval widened by `sqrt((1+ρ)/(1−ρ))` of the fit's own lag-1 residual
correlation. Also fit the series with a fixed term per thread removed (0.23 MiB
on members 1–4, 0.17 on 5–7, 0 on mounts). Verdict per instance:

| Verdict | Condition (MiB/h) |
| --- | --- |
| LEAK | raw and threads-removed lower bounds above 2, and the threads-removed slope of the last hour above 2; and, if the process gained a Raft leadership after age 55 minutes, the same on the blocks after the last gain (at least 6), else UNRESOLVED |
| BELOW | raw: upper bound below 2 |
| THREADS | raw lower bound above 2, threads-removed upper bound below 2: growth goes with the thread count, which must then be shown to level off |
| UNRESOLVED | anything else |

A gain is a "became leader" log line or a `raft-status` sample turning LEADER
(both can miss one). The limit 2 MiB/h is twice the widest 95 % half-width among
the first run's long instances (±0.03 to ±1.0). **A role is LEAK if any judged
instance is; otherwise it has the verdict of its longest judged instance.**
NOTRUN without one; an endurance PASS needs W to pass and every role BELOW.
`VmHWM` within the D4 bounds (member 2048 MiB, mount 1024 MiB) stays as a
ceiling. `raft-status` samples exist
only with `sample10.py`.

**Expected resolution.** In the first run, members 1–4 had a median residual of
1.4 MiB about a fit of 5 minute medians (largest 3.7) with no lag correlation.
At that median the 95 % half-width is about ±3.2 MiB/h with 12 blocks, ±1.4 with
20 and ±0.8 with 28 (about 2.5 times wider at the largest residual). So an
instance of about 2 h cannot show BELOW, and shows LEAK only above about
5 MiB/h.

**The first run under it.** W: 6 of 97 windows exceed the threshold (the present
rule fails 18). All six are in the windows at minutes 1–11 and 21–31 of the run:

| Window | Role | Fitted MiB/h | Threshold | Present rule |
| --- | --- | ---: | ---: | --- |
| 000 | member 1 | 34.1 | 23.3 | PASS |
| 000 | member 2 | 48.2 | 23.3 | FAIL |
| 000 | member 3 | 39.4 | 23.3 | FAIL |
| 000 | mount 0 | 86.2 | 23.3 | FAIL |
| 000 | mount 1 | 53.9 | 23.3 | PASS |
| 003 | member 1 | 29.9 | 24.1 | PASS |

Member 1's first instance has two consecutive ones, so **W fails this run** on
growth at its start. H: mount instances +1.0, +1.1, +1.3 MiB/h and member 6 +1.2
(+0.7 with threads removed) are BELOW; members 1–5 and 7 are NOTRUN. Those small
mount slopes are above zero: BELOW means under the limit, not flat. Limits: both
checks' constants come from this run, so it does not validate them; W sees only
growth above about 25 MiB/h; H sees nothing under 2 MiB/h (48 MiB a day); removing
a per-thread term would hide memory that leaks in step with the thread count. I
did not exempt the run's first windows, which would be fitting the rule to the
result.

## Second run (diagnostic): fixed before the start

Written and committed before the run. **It is not the gate schedule** and
qualifies nothing.

- **Source:** devel `0b2c6c583828c9839e2b0bfe58a18a729d9f3de4`, no change.
  It is not the first run's `ced200c52`: waves 129 and 130 changed client memory
  paths (`bufpool.c`, `node_cache.c`, `write.c`, `inode_rpc.c`, `ops.c`,
  `lookup.c`, `append.c`), the server's `packer.c`, the `Makefile` and the test
  harness `tests/k33_daemons.py`. `scripts/soak.py`, `scripts/soak/`,
  `scripts/rss_plateau.py` and the soak tests are identical. So the two runs are
  not a like-for-like pair.
- **Schedule:** `--hours 4 --profile endurance --schedule-scale 4`. Five clean
  stops (40, 80, 120, 160, 200 minutes: members 5, 3, 2, 1, 4), SIGKILL of member
  5 at 232 minutes, restart of mount 0 at 236. **Members 6 and 7 are never
  added**, so "Raft members against others" can only compare members 1–4 with
  member 5.
- **Samplers beside the soak**, read-only:
  [`sample10.py`](../../../scripts/evidence/s8/sample10.py) (every 10 s `VmRSS`,
  `VmHWM`, threads, descriptors, `Anonymous` by PID and start time; every 300 s
  `raft-status` of each member),
  [`rss_mappings_sample.py`](../../../scripts/evidence/measurement/rss_mappings_sample.py)
  every 30 s, and `sample.sh` through `run.sh`. They read `/proc` and may perturb
  timing slightly; `raft-status` opens a short connection to each member.
- **Recorded, not the point:** the present rule's verdict.

Source copied and built as for the first run (`EFS_GIT_ID=0b2c6c583828`,
`EFS_GIT_BRANCH=devel`); its build log, binary hashes and checksums go in
`run4hs4-extra/`, leaving the first run's files unchanged. With
`E=$HOME/efs-artifacts/s8-20261127/run4hs4-extra` and
`export SCREENDIR=$HOME/.screen`, samplers first:

```bash
mkdir -p $E && cp ~/efs-artifacts/s8-20261127/sample10.py $E/
```

```bash
screen -dmS s8-samp10 python3 $E/sample10.py $HOME/efs-s8/src $E $HOME/efs-artifacts/s8-20261127/run4hs4/rc
```

```bash
screen -dmS s8-maps sh -c "echo \$\$ > $E/maps.pid; exec python3 $HOME/efs-s8/src/scripts/evidence/measurement/rss_mappings_sample.py $HOME/efs-s8/run4hs4/w $E/mappings.jsonl 30"
```

```bash
screen -dmS s8-run4hs4 bash ~/efs-artifacts/s8-20261127/run.sh run4hs4 0b2c6c583828c9839e2b0bfe58a18a729d9f3de4 300 --hours 4 --profile endurance --schedule-scale 4
```

The mapping sampler is stopped by the PID in `maps.pid` after the run; the other
ends by itself. Analysis: `slopes.py OUT $E/samples10.jsonl`.

**What result means what**, with H as defined above:

- **Leak:** a member role is LEAK. For members 1–5 this is one run's evidence: no
  instance of theirs in the first run was long enough, so "the same role in both
  runs" cannot be tested for them. For a mount, LEAK in both runs; the first run's
  mount instances are BELOW.
- **The rule:** members 1, 3, 4 and 5 and both mounts are BELOW and member 2 is
  not LEAK. Member 2's two instances last about 2 h each, too short to show BELOW
  (see the expected resolution); an UNRESOLVED member 2 is not a finding. Then
  growth does not persist at long age at a rate of 2 MiB/h or more, and the
  failures of the present rule are the rule's and the warm-up's.
- **Neither:** anything else, including THREADS and UNRESOLVED. It is reported as
  such, with the thread slope of the last hour.
- **Members 1–4 against 5:** a member differs if its longest instance's raw
  interval lies wholly above, or wholly below, member 5's.
- Every instance of 30 minutes or more also gets a slope with its interval from
  age 10 minutes. That includes warm-up and decides nothing.

## Second run: result

**Reading by the pre-registered rules: Neither.** No member role is LEAK and
neither mount is. "The rule" is not met either: members 1, 3 and 4 and both
mounts are UNRESOLVED. Only member 5 is BELOW.

- **Present soak rule: FAIL**, 10 of 105 windows (first run: 18 of 97; not a
  like-for-like pair). `result.json` records that assertion as the reason. 7 of 7
  scheduled events completed and 17 of 17 verifies passed.
- **Run:** 11:53:05Z to 15:56:10Z on Nov 27, `amd`, same environment and
  commands as above. Idle at preflight. Sampler `errors.log` empty; 10206 process
  samples and 495 mapping samples.
- **Build:** 11:40:20Z, 19 `warning:` lines; binaries in the table below.
- **Status polls:** the 9 non-zero status results in `timeline.jsonl` all fall
  between a scheduled event's start and end.
- **Peaks:** `VmHWM` 27–113 MiB per member and at most 194 MiB per mount, within
  the D4 bounds.

| Binary | sha256 |
| --- | --- |
| `efsd` | `e58ed09cfab36a42c901f3d9762a29faa5f1f887cc82ee7709af904366b06501` |
| `tests/faults/efsd` | `f318b0f6ffc392c3df13e5a573692d9646bdd917f6e77fbbdb0b05ba6ce8123c` |
| `efs-fuse` | `113dbfa5003d3c1f916523f68ff2aedb580dede1cd9e1dad650a008c27781522` |
| `efs-mgmt` | `fd976adb77e2bc7619c0624f8334257241979a443a99795f71607eaf3526ccd5` |
| `efs-bench` | `b9452e759f94534d7356a7d53dd6c4a8f044a69191d7a1f7140b9939157f55da` |

### H by instance (MiB/h [95 %])

Output of [`slopes.py`](../../../scripts/evidence/s8/slopes.py) as committed at
`531d13c55`, before the run; it has not changed since.

| Instance | Life min | From age 10 min | H: from age 60 min | H: threads removed | Last hour, threads removed | Threads/h, last hour | Verdict |
| --- | ---: | --- | --- | --- | ---: | ---: | --- |
| mount 0 | 237 | +8.6 [+4.7, +12.4] | +4.3 [+1.4, +7.1] | +4.3 [+1.4, +7.1] | +0.9 | 0.0 | UNRESOLVED |
| mount 1 | 242 | +7.3 [+3.9, +10.6] | +4.7 [+2.1, +7.3] | +4.7 [+2.1, +7.3] | +1.4 | 0.0 | UNRESOLVED |
| member 1, first | 161 | +4.7 [+3.9, +5.4] | +3.2 [+2.5, +3.9] | +1.7 [+1.1, +2.4] | +2.2 | +0.3 | UNRESOLVED |
| member 1, second | 82 | +3.2 [+2.3, +4.0] | - | - | - | - | - |
| member 2, first | 121 | +4.1 [+2.3, +5.9] | +0.6 [-0.8, +1.9] | +0.5 [-1.6, +2.6] | +0.5 | +0.3 | BELOW |
| member 2, second | 122 | +3.5 [+2.8, +4.2] | +2.6 [+1.2, +4.0] | +2.7 [+1.2, +4.1] | +2.7 | -0.1 | UNRESOLVED |
| member 3, first | 81 | +6.7 [+4.9, +8.6] | - | - | - | - | - |
| member 3, second | 162 | +8.2 [+5.1, +11.3] | +7.6 [+0.8, +14.4] | +5.1 [+3.9, +6.3] | +3.2 | -4.5 | UNRESOLVED |
| member 4, first | 201 | +5.5 [+2.6, +8.4] | +2.9 [-0.3, +6.0] | +1.8 [+1.0, +2.6] | +1.4 | -15.6 | UNRESOLVED |
| member 4, second | 42 | +13.0 [+9.9, +16.2] | - | - | - | - | - |
| member 5, first | 41 | +1.8 [-0.3, +3.9] | - | - | - | - | - |
| member 5, second | 192 | +1.5 [+1.1, +1.9] | +1.0 [+0.8, +1.2] | +0.8 [+0.7, +0.9] | +0.7 | -1.7 | BELOW |

The column from age 10 minutes includes warm-up and decides nothing.

- **Members 1–4 against 5** (longest instances, raw): member 1 differs
  (+2.5 to +3.9 against +0.8 to +1.2). Member 2 differs only marginally: its
  lower bound is above member 5's upper bound by 0.015, and its "longest"
  instance is longer than the other by 60 s, whose interval overlaps. Members 3
  and 4 do not differ by this rule; their intervals are wide. All four point
  slopes are above member 5's. Member 5 is not a clean control: it hosts no Raft
  group (`raft.log` 8 bytes) and ended with a 123 MiB store against
  742–1568 MiB. Members 6 and 7 were never added.
- **Not flat either way:** member 5, BELOW, still grows (+1.0 [+0.8, +1.2]).
  Member 1's first instance has a lower bound above 2 raw but not with threads
  removed.
- **The near miss:** member 3's second instance has +5.1 [+3.9, +6.3] with
  threads removed and +3.2 in the last hour. Of the three conditions only the raw
  lower bound (+0.8) fails; that condition was added before the run. Post hoc,
  without it the instance would still be UNRESOLVED: on the 6 blocks after its
  last leadership gain the threads-removed slope is +2.4 [-4.3, +9.1].
- **The expected resolution was wrong.** It promised about ±1.4 MiB/h at 20
  blocks and ±0.8 at 28. Raw half-widths were ±0.7 (member 1), ±1.4 (member 2)
  and ±0.2 (member 5), but ±6.8 (member 3, 20 blocks), ±3.2 (member 4, 28) and
  ±2.6 to ±2.8 (mounts, 35–36). Steps widened them. Members 3 and 4 each stepped
  by about 8 MiB and gained about 25–30 threads at an age of 80–85 minutes, when
  another member's stop gave them a leadership.

### W and the present rule

W: 10 of 105 windows exceed the threshold (window 000: members 1–4 and both
mounts; 004: members 2–4; 019: member 4), no instance in two consecutive ones, so
**W passes this run**. Under the proposed criterion the run still does not pass,
because H needs every role BELOW. The 10 windows over W's threshold and the
present rule's 10 failures share no window-and-role pair. The failures are at
instance ages of 51 to 182 minutes, so they are not warm-up; three are on member
5 (windows 013, 015, 016; ages 111 to 141 minutes; 9.5, 5.0 and 8.4 %).

### Post hoc: where the growth is (decides nothing)

From [`detail.py`](../../../scripts/evidence/s8/detail.py), written after the
result:

- In the long instances the growth is anonymous memory; file-backed resident
  memory did not grow and thread stacks stayed under 1 MiB.
- **Mounts:** after age 60 minutes most of the growth is one step each (mount 0
  +7.9 MiB at age 107, mount 1 +6.9 MiB at 182) inside one anonymous mapping of
  98316 KiB, present in every sample from age 16 minutes on. Its resident part
  went from 64.3 MiB to 80.8 and 72.5 MiB, so if it is one mapping (the sampler
  keys by size) it can add at most about 15 and 24 MiB more. Its owner was not identified. About 3 MiB per mount grew
  elsewhere. The first run's mounts were BELOW on older source; the difference is
  not attributed.
- **Member 4** after its last leadership gain (ages 90 to 201 minutes): raw
  +0.3 [-1.1, +1.7], threads removed +2.1 [+0.9, +3.2] (its threads fell).
- `raft.log` ended at 619–1413 MiB on members 1–4, one file each: no rotation, as
  computed above.

### Host

The 1 minute load average was 12.5 in the sample at 15:48:10Z, in the last eight
minutes of the run (the other samples were at most 3.1; first run at most 4.9);
the cause was not recorded. Four directories of other sessions (`efs-merge101`,
`efs-taskGH5`, `efs-taskHD`, `efs-taskHE`) listed at 11:40Z were gone at 16:00Z,
before this session removed `~/efs-s8`; this session did not remove them. After
the run: the mapping sampler stopped by PID, `~/efs-s8` removed, no EFS process,
screen or mount left.

## K183 step 1: one-hour heap profile

Not a gate; decides nothing. **Result: no server memory growth in this hour, and
no allocation site in `efsd` without a limit was found.** The 2.6–7.6 MiB/h of
the 4 hour runs did not appear here (3 servers instead of 5, no server stopped,
65 minutes).

**What was run.** Source `42923e467`, amd (32 CPUs, 119 GB, glibc 2.43), TCP on
loopback, O_DIRECT, quota 8G. Three servers; member 1 under valgrind 3.26.0
massif (heaptrack is not installed), built for baseline x86-64
(`EXTRA_DEFS="-march=x86-64-v3 -mtune=generic"`) because valgrind cannot run the
AVX-512 build; members 2 and 3 native. Two mounts. Load for 3900 s: the long
run's load below (the soak's writers and verifies plus the rename/delete lane).
512 files, 30416 acknowledged `fsync` writes, 15200 create–rename–delete cycles,
4 full read-backs on both mounts: no call failed, exit 0. `raft.log` grew from 4
to 350 MiB on each server without rotating. Group 0 was led by member 1 and
group 2 by member 2 throughout.

```bash
make -j32 EFS_GIT_ID=42923e467ed2 all tests/faults/efsd
```

```bash
gcc -O2 -Wall -Wextra -shared -fPIC -o heapstat.so heapstat.c -lpthread
```

```bash
python3 k183/run.py massif TREE HELPERS WORK OUT 42923e467ed25c8eb2013381cd20a3aa6501381e 3900 VGTREE/tests/faults/efsd
```

```bash
python3 scripts/evidence/k183/massif_sites.py OUT/massif.vgdb.*
```

(`VGTREE` is a second copy of the source built with the `EXTRA_DEFS` above;
[`run.py`](../../../scripts/evidence/k183/run.py) takes a snapshot of member 1
every 10 minutes. The copy that ran, `67ef40c7…` in `binaries.txt`, did not yet
take the 10 minute memory maps added for the long run.)

**Measured.** Member 1's live heap at minutes 10, 20, …, 60: 37.7, 36.8, 33.5,
38.0, 36.8, 34.2 MiB; short peaks to 60 MiB. Members 2 and 3, heap in use,
10 minute medians 36.0–39.3 MiB; anonymous memory 45 → 47 → 42 and
42 → 44 → 41 MiB. Mounts: client 0 heap in use rose 125 → 217 MiB in the first
30 minutes and then stayed about level, while its anonymous memory kept rising,
106 → 235 MiB; client 1 heap 89 → 188 MiB then level, anonymous level at
167 MiB. Massif sees `malloc` only: not direct `mmap`, thread stacks or free
space held by the allocator.

**Allocation sites in `efsd` and what limits each** (member 1, KiB at the six
snapshots; sites from
[`massif_sites.py`](../../../scripts/evidence/k183/massif_sites.py)). Limits are
from reading the code, not from forcing them.

| Site | KiB | Limit |
| --- | --- | --- |
| `raft_disk.c` record buffer | 8192 | one per process |
| `raft_disk.c` command cache | 4095–4082 | 2 MiB per hosted Raft group, trimmed |
| `reclaim.c` fence tables, `raft_host.c` start-up tables, request receipts, telemetry ring, KV open | 6144, 4337, 640, 513, 102 | fixed at start |
| `handler.c` per-connection request and reply buffers | 2800–5200 | at most 1 MiB each per connection thread, freed when it ends; at most 4096 connections; idle pooled ones closed after 30 s. No total byte limit: the product of those is about 8 GiB |
| `query_disk.c` index state | 2269 + 2048 | one generation held, two during a refresh, inside a 256 MiB budget |
| `query_catalog.c` | 112 | per index generation |
| KV memtable (`kv_lsm.c`) | up to about 3100 | memory budget, 128 MiB on this host; applies are refused at it |
| KV memtable copy for a snapshot (peak only) | 2253 | freed with the snapshot |
| KV block cache (`kv_seg.c`) | 650–1400 | 256 blocks of about 8 KiB per open segment, freed with the segment |
| KV sparse index, block hashes, bloom filters | up to about 510 | per segment: one index entry per block, hashes at most 128 KiB |
| `iostats.c`, `store.c` I/O buffers | 71–156, 136 | one per live thread, freed when it ends |
| KV scratch buffers, heartbeat, inode rows | at most 65, 66, 50 | largest item seen; fixed; stored inodes |
| packer pass, AppendEntries frames (peak only) | 6336, 3072 | freed after the pass; frames queued for a peer at most 16 MiB and 2048 |

**Connection buffers on reconnect.** They are allocated again: each connection
has its own thread, the two buffers are thread-local, grown by `realloc` on the
first frames that need them (`handler.c:238`, `:533`) and freed by
`server_handler_tls_cleanup()` when that connection's thread ends
(`efsd.c:667`).

**Mount memory (outside the verdict).** **No limit is shown to bound mount 0's
rise.** File bodies in `efs-fuse` come from one pool (`src/client/bufpool.c`):
`EFS_DCACHE_HARD_BYTES` 256 MiB, plus `EFS_DCACHE_DRAIN_BYTES` 64 MiB, plus
`EFS_DCACHE_READ_BYTES` 64 MiB, so at most **384 MiB** of buffers (320 MiB for
writes); no cgroup limit lowers it on amd. 128 KiB buffers come from 32 MiB slabs
that are never freed. But in the long run's memory maps of mount 0 the mappings of
that slab size were level from load minute 20, and the ones still filling at
minute 57 were 44.0 MiB (33 resident) and 23.5 MiB (19 resident), not multiples
of it. **Their owner is not identified.**

| mount, step 1 | resident anonymous, MiB | heap in use, MiB | expected to level off at |
| --- | --- | --- | --- |
| 0 | 106 → 235 | 125 → 217 | about 280 MiB if no new mapping appears (inferred: at minute 57 of the long run 251 MiB resident, about 30 MiB of its large mappings untouched) |
| 1 | level at 167 | 89 → 188 | reached |

The long run's result table lists both mounts against these figures.

Two limits grow with **what is stored, not with time**: block cache and sparse
index are per segment, and the number of segments is not capped at 64 (level 1
may exceed it). Here the 25 segments hold 1.7 MiB per server.

Evidence (Mac): `/Users/mike/efs-artifacts/k183-12h-20261127/`,
`SHA256SUMS.step1` (28 files: build logs, binary hashes, snapshots, samples,
server logs, store sizes), its own sha256
`f44ad1368dd7ace9a0b7542ef467d58f7a4b48498f7e675defc554fcca869787`.
`efsd` under massif `de8fcf38…`, native `tests/faults/efsd` `4d8a5e0c…`; full
values in `binaries.txt` there.

## K183: growth around server stops in the 4 hour runs (post hoc)

Decides nothing. Asked while the long run was running; computed from the saved
10 second `VmRSS` samples by
[`events.py`](../../../scripts/evidence/k183/events.py):

```bash
python3 scripts/evidence/k183/events.py /Users/mike/efs-artifacts/s8-20261127/run4h/out /Users/mike/efs-artifacts/s8-20261127/run4hs4/out
```

Each server process, from age 10 minutes to its own stop, is split exactly into
**event windows** (10 s before a stop, crash or join of *another* member until
120 s after it ended) and the **quiet** stretches between. First run
(`ced200c52`, an event every 10 minutes); second (`0b2c6c583`, every 40).

| member (processes) | 1st: quiet MiB (MiB/h) | 1st: event MiB (windows) | 2nd: quiet MiB (MiB/h) | 2nd: event MiB (windows) |
| --- | --- | --- | --- | --- |
| 1 (5; 2) | +32.0 (+14.3) | +23.8 (21) | +12.1 (+3.5) | +0.5 (5) |
| 2 (5; 2) | +7.4 (+3.4) | +21.1 (19) | +12.0 (+3.4) | -4.8 (5) |
| 3 (6; 2) | -12.5 (-5.6) | +46.2 (20) | +5.6 (+1.6) | +10.8 (5) |
| 4 (5; 2) | +14.2 (+6.2) | +25.1 (22) | +8.6 (+2.5) | +8.7 (5) |
| 5 (5; 2), no Raft group | +12.2 (+5.6) | -4.3 (21) | +9.4 (+2.8) | -1.4 (4) |
| 6 (1), **never stopped**, no Raft group | +8.9 (+4.7) | -7.9 (17) | - | - |
| 7 (1), **never stopped**, no Raft group | +4.2 (+3.5) | -0.8 (10) | - | - |
| all | **+66.5 (+4.7)** over 14.2 h | **+103.2** over 5.2 h (130) | **+47.8 (+2.7)** over 17.4 h | **+13.9** over 0.9 h (24) |

- **The two never-stopped servers** (first run, members 6 and 7, no Raft group)
  did not step at events (-7.9 and -0.8 MiB) and rose between them (+4.7 and
  +3.5 MiB/h). They lived under 3 hours.
- **Servers between their own stops did step.** First run: 61 % of the growth
  fell in event windows, 27 % of the time; 14 windows rose by 5 MiB or more
  (+104 MiB together), on members 1–4 only. With the windows moved 5 minutes into
  quiet time they hold -9.1 MiB, so the rise goes with the events, not with the
  sawtooth. Second run: 77 % of the growth was **between** events, on every
  member; its event windows (+13.9) are not told apart from moved ones (+12.6),
  though single steps of 7–9 MiB are visible (member 4 at minute 80, member 3 at
  minute 160).
- **The steps came with threads.** All 14 rises of 5 MiB or more that have a
  thread sample on both sides (13 in the first run, 1 in the second) came with 9
  to 43 more threads. That fits new connection threads, whose buffers are
  described above, after reconnects and leadership moves; it is a coincidence in
  counts, not a shown cause, and idle pooled connections are closed after 30 s.
- With a 300 s tail the first run splits +47.1 quiet / +122.7 event; its moved
  control then overlaps the next event and controls nothing.
- Limits: first-run processes of members 1–5 lived at most 50 minutes, so their
  quiet growth includes warm-up; "quiet" in a run with stops is not steady load
  without any.

### Keep the running run; the run with stops runs beside it

The running run is not stopped: 77 % of the second run's growth was between
events, which is what it tests. The run with stops was first planned to follow
it on amd; the coordinator gave it a second host instead. Its rule is
[below](#k183-stop-run-decision-rule-fixed-before-the-start).

## K183 long run: decision rule, fixed before the start

Written and committed before the run was launched. K183 stays a blocker until
this run is judged. The question: is `efsd` memory bounded?

**Scope (added during the run, after the split of the 4 hour runs below).** This
run stops no server. A "bounded" verdict from it means **bounded under steady
load with no server stopped**, nothing more. Server memory stepped around server
stops in the earlier runs, so this run alone does not settle K183, whatever the
rule below says about the row. No constant or verdict condition changed.

**Run.** Source `42923e467` (devel), built on amd. Five servers, two mounts, TCP,
one host, ports 18600–18606, 12.5 h of load, **no server is stopped**
(`--schedule-scale 1000` empties the soak's schedule). Load: the soak's two
writers (create, overwrite, truncate, shared append, stat and list, full
read-back every 15 minutes) plus one lane the soak does not have: create 4 KiB,
`fsync`, `rename`, read back, `unlink`. Driver
[`run.py`](../../../scripts/evidence/k183/run.py). Once a minute: every process's
resident memory and anonymous memory, heap in use read inside the process by a
preloaded helper ([`heapstat.c`](../../../scripts/evidence/k183/heapstat.c),
not product code), each member's `raft.log` size and inode, and `raft-status`.

```bash
python3 k183/run.py long TREE HELPERS WORK OUT 42923e467ed25c8eb2013381cd20a3aa6501381e 12.5
```

```bash
python3 scripts/evidence/k183/judge.py OUT
```

[`judge.py`](../../../scripts/evidence/k183/judge.py) is the rule; its constants
do not change after the launch. The soak's own verdict still applies the old RSS
rule and does not enter.

**What is judged.** For each of the five servers, two series: resident memory
and heap in use. Every once-a-minute sample enters, as 10 minute medians. The
window is from load hour 2 (warm-up) to the end of the load. Two straight-line
fits with 95 % intervals: the whole window, and its second half.

- **flat:** the second half's upper bound is under 0.5 MiB/h; or the whole
  window's upper bound is under 0.5 and the second half's under 1.0.
- **growing:** not flat, and either the second half's lower bound is over
  0.5 MiB/h, or the whole window's lower bound is over 0.5 and the second half's
  is over 0.
- **undecided:** anything else.

**Sawtooth.** Only one rotation per member fits in 12.5 h, so two cycles cannot
be compared; the rule uses the drop at the rotation. If a series' median in the
30 minutes after its member's rotation (5 minutes left out on each side) is
5 MiB or more below the 30 minutes before, it follows `raft.log` and the slopes
are not used. Instead: what stays after the fall, minus the median of the first
hour of the window, per hour between them. 0.5 MiB/h or less is flat, over 1.0
is growing, between is undecided. Without such a drop (what the one-hour heap
profile suggests), the whole series is judged. If one server's series follows
`raft.log`, a growing series of that kind on a server that never rotated is
undecided, not growing.

**Verdicts, in this order.**

1. **Incomplete** (blocking stays, run again) if any of: under 12 h of load; a
   server restarted or disappeared; after warm-up, a Raft group's leader or term
   changed, or any `low_capacity` or `capacity_stepdowns` is nonzero; no member
   rotated `raft.log` at least 35 minutes before the end; a server series misses
   more than 10 % of its samples.
2. **Leak** (K183 stays blocking) if any server series is growing.
3. **Bounded** (K183 goes to VERIFY) if all ten server series are flat. (The
   scope note above, added during the run, says this run alone does not settle
   the row; the row decision is the coordinator's.)
4. Otherwise **incomplete**.

"Bounded" means (with no server stopped): after warm-up and across a `raft.log` rotation, no server
series grew by 0.5 MiB/h (12 MiB a day) or more under this load. A slower leak is
not excluded. Rotation times are reported per member; a member that did not
rotate has only the whole-series judgement. The mounts get the same table and a
line of their own and decide nothing.

**Power, checked before the start.** On simulated 12.5 h series with 10 minute
noise of 0.7 and 1.1 MiB the rule calls a flat series flat, 1 MiB/h growing,
growth that starts at hour 7 growing, and both sawtooth cases correctly, each in
at least 95 % of 200 trials (`judge.py --self-test`). Longer-lived servers of the
second 4 hour run had 0.4–2.8 MiB of such noise, so a noisy series can come out
undecided.

## K183 long run: result

**Verdict: BOUNDED** by the rule above, for **steady load with no server
stopped only**. All ten server series (resident memory and heap in use, five
servers) are flat. Alone this does not settle K183; see also the
[run with stops](#k183-stop-run-result).

**Run.** Source `42923e467ed25c8eb2013381cd20a3aa6501381e`, amd (32 CPUs,
119 GB, Linux 7.0.0-43, glibc 2.43, gcc 15.2.0, Python 3.14.4), TCP on loopback,
O_DIRECT, quota 8G, fault daemon `tests/faults/efsd` `4d8a5e0c…`, `efs-fuse`
`763f57fb…`, `efs-mgmt` `29cc7824…`, `heapstat.so` `ec3feea2…`, driver `run.py`
`ccd6bd6b…` (the file committed in `10aa5357e`; full values in
`long-command.txt` of the evidence). Command as in the rule, 12.5 h.
Load ran 20:09:37–08:39:37Z (Nov 27–28); the process ended at 08:41:42Z with
rc 1.

**What the calls did.** 358,019 `fsync` and 44,753 append-plus-`fsync`
acknowledgements; 178,734 cycles of create, write, `fsync`, `rename`, read back
and `unlink`, none failed; all 51 full read-back verifies passed, the last after
both mounts were remounted. The rc 1 is the soak's old RSS rule, its last step:
8 of 350 windows above 5 % (5.1–7.5 %; member 5 three, member 4 two, members 1
and 3 and mount 0 one each). It does not enter the verdict.

**Judged** with [`judge.py`](../../../scripts/evidence/k183/judge.py) at
`76ea0a8a2` and with the copy committed before the launch (`10aa5357e`). Both
print the same verdict tables, rotation times and verdict; the newer one adds
thread columns to the descriptive table.

MiB/h with 95 % interval, load hours 2–12.5. Resident levels are medians of the
first and last load hour; "across its rotation" is the median of the 30 minutes
after minus the 30 minutes before (5 left out on each side).

| server | resident: whole | resident: late half | heap: whole | heap: late half | resident MiB, first → last | resident across its rotation, MiB | verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | +0.09 [-0.01, +0.18] | -0.07 [-0.25, +0.12] | +0.04 [+0.00, +0.09] | -0.05 [-0.14, +0.04] | 42.7 → 45.0 | +1.4 | flat |
| 2 | +0.30 [+0.17, +0.42] | +0.48 [+0.21, +0.75] | +0.08 [+0.02, +0.13] | +0.03 [-0.10, +0.17] | 49.0 → 55.1 | +2.2 | flat |
| 3 | +0.21 [+0.02, +0.39] | +0.41 [+0.02, +0.81] | +0.06 [+0.01, +0.11] | +0.05 [-0.04, +0.14] | 51.8 → 57.7 | +2.8 | flat |
| 4 | +0.06 [-0.03, +0.15] | -0.04 [-0.20, +0.11] | +0.01 [-0.09, +0.10] | -0.07 [-0.35, +0.21] | 33.2 → 35.2 | +0.4 | flat |
| 5 (no Raft group) | -0.03 [-0.15, +0.09] | -0.14 [-0.40, +0.12] | -0.00 [-0.07, +0.06] | -0.07 [-0.24, +0.10] | 25.0 → 24.5 | - | flat |

- **Closest to the limit: members 2 and 3**, two of the three the stop run
  judges. Both are flat only by the second clause (whole-window upper bound 0.42
  and 0.39 under 0.5; late-half upper bound 0.75 and 0.81 under 1.0), and both
  late-half resident slopes are above zero (lower bounds +0.21 and +0.02). By 10
  minute medians member 2 stayed at 51–54 MiB from hour 2 to 9.8 and 53–56 from
  hour 10; member 3 at 53.5–57.6 and then 56.5–59.2. So each sits about 2 MiB
  higher from around its own rotation (hour 10.17) on, in resident and anonymous
  memory, with the heap in use slope about zero. Description only; the cause is
  not identified, and the run is too short after it to show whether it stays.
- **`raft.log` rotations, load hours:** member 1 at 7.28, members 2, 3 and 4 at
  10.17; member 5 did not rotate. No server's resident memory fell across its
  rotation (the rule looks for a fall of 5 MiB or more), so every series is
  judged by its slopes. The profile's
  expectation held: server memory did not follow `raft.log`.
- Server thread counts drifted down (0.13–0.54 an hour).

**Mounts (decide nothing). Neither stayed at the level predicted after step 1.**
No call through either mount failed.

| mount | predicted | resident anonymous MiB | judge, resident / heap in use |
| --- | --- | --- | --- |
| 0 | about 280 | hour 0 median 228, up about 26 an hour from hour 2 to 8 to a peak of 474 at hour 9.1, down to 263 within a minute, 339 at the end | undecided / undecided |
| 1 | 167 | 165 → 199, rising to the end | growing (+3.0 MiB/h) / flat (+0.46) |

- Mount 0's fall: heap in use went from 435 to 192 MiB (`mmap`ped part 398 → 183,
  in-use arena space 37 → 9). In the 10 minute memory maps one anonymous mapping of 188 MiB
  (179 resident at hour 8.7) had gone by hour 9.3, and another (94 MiB, 70
  resident) existed at hour 12.5. So much of the rise sat in a large allocation
  that grew and was later released whole. **Its owner and what releases it are
  not identified**, and it is not shown how large it can get; the earlier 280 MiB
  prediction assumed no new mapping and was wrong. No verify and no mount log
  line other than `fsync-split` timing falls near the release.
- Mount 0 alone carries the added create/`rename`/`unlink` lane (and attaches
  through member 1); mount 1 does not. After the release it rose again at a
  similar rate (263 → 339 in 3.4 hours, about 23 an hour). That does not show the
  lane causes it.
- Mount 1's rise sits mostly outside `malloc` (+2.6 of +3.0 MiB/h).

**What this does not show.** Growth slower than 0.5 MiB/h; behaviour with
servers stopping (the earlier 4 hour runs grew with stops); RDMA; more than one
host; more files than this load makes.

Evidence: `amd:/home/maik/efs-artifacts/k183-12h-20261127/` and, on the Mac,
`/Users/mike/efs-artifacts/k183-12h-20261127/`; `SHA256SUMS.long` (644 files:
`long/`, the six minute `smoke/`, console, command and exit files), verified on
the Mac, its own sha256
`b8814396af2c5222f1f245b244c6c624c400aef871441942234a366279b0a0a8`. Member
stores and the build tree are not kept.

```bash
python3 scripts/evidence/k183/judge.py /Users/mike/efs-artifacts/k183-12h-20261127/long
```

## K183 stop run: decision rule, fixed before the start

Written and committed before this run was launched. The question: does `efsd`
memory stay bounded on servers that are never stopped while others are stopped
and restarted again and again?

**Host.** intel1 (Intel Core Ultra 7 256V, 8 cores, 15 GB, no swap, gcc 14.3.1,
glibc 2.39, kernel 6.12), not amd. The verdict uses only this run's own series and the thresholds
below, so it may be judged there. The difference between this run and the
no-stop run on amd (gcc 15.2, glibc 2.43) cannot be read as an effect of the
stops: host, compiler and C library differ too.

**Run.** Source `42923e467`, as the no-stop run, with the same soak load, five
servers, two mounts, TCP, one host, 12.5 h, here on ports 18700–18706.
**Members 1 and 4 are stopped in turn**, one every 20 minutes from minute 20:
member 1 `SIGTERM`, member 4 `SIGTERM`, member 1 `SIGKILL`, member 4 `SIGKILL`,
and again; down 5 s, restarted, then the soak waits for clean protection. 37
stops, the last at second 44400; 32 are scheduled at or after the end of the
warm-up. Members 2, 3 and 5 are never stopped. Group 0 is on members 1–3 and
group 2 on members 2–4, so each keeps two of three voters. Mount 0 attaches
through member 1. Each rename/delete cycle here runs in a child process with a
180 s deadline (in the no-stop run it runs inside the driver), so a call held by
a stop is bounded; that lane's rate differs between the two runs. A failed cycle
is recorded with its error, both names are removed and the run goes on: it is a
separate finding about the file system calls, reported with the syscall and
error, and does not enter the memory verdict. A failed call of the soak's own
writers or verifies still ends the load, as before.

Build in TREE (a `git archive` of `42923e467`), then the helper into HELPERS:

```bash
make -j8 EFS_GIT_ID=42923e467ed2 EFS_GIT_DESCRIBE=archive/raw-evidence-20261021-4668-g42923e467 EFS_GIT_BRANCH=devel all tests/faults/efsd
```

```bash
gcc -O2 -Wall -Wextra -shared -fPIC -o HELPERS/heapstat.so scripts/evidence/k183/heapstat.c -lpthread
```

`tests/faults/efsd` `7f11d959…`, `efs-fuse` `16ca602d…`, `efs-mgmt`
`d863c2a0…`, `heapstat.so` `f5acb22e…`; `run.py` on the host `773e643f…`, the
file committed with this rule. WORK and OUT must not exist; the run is started
in a `screen` with `TMPDIR` on the same disk:

```bash
python3 k183/run.py stops TREE HELPERS WORK OUT 42923e467ed25c8eb2013381cd20a3aa6501381e 12.5
```

```bash
python3 scripts/evidence/k183/judge.py --stops 1,4 OUT
```

**What is judged.** Resident memory and heap in use of members **2, 3 and 5**:
six series. The fits, the flat / growing / undecided thresholds, the 2 h
warm-up, the 10 minute medians and the sawtooth test are those of the no-stop
rule, unchanged. Members 1 and 4 and the mounts are not judged.

**Verdicts, in this order.**

1. **Incomplete** if any of: under 12 h of load; member 2, 3 or 5 restarted,
   disappeared or has 1 MiB or more swapped out in a sample; a stop of member 1
   or 4 was not followed by the rejoin; fewer than 25 completed stops at or
   after the warm-up; in `raft-status` of members 2 and 3 after the warm-up,
   either group without exactly one leader among those two, its leader or term
   changed, or `low_capacity` or `capacity_stepdowns` nonzero; a judged series
   misses more than 10 % of its samples.
2. **Leak** if any of the six series is growing.
3. **Bounded** if all six are flat.
4. Otherwise **incomplete**.

Two changes from the no-stop rule's conditions. No `raft.log` rotation is
required (the no-stop run covers rotation); one that happens is tested for the
drop as before, except that a rotation before the warm-up ends is ignored, and
a fall of 5 MiB or more at a rotation before load hour 3.6, too early to leave
an hour of baseline, makes that series undecided. Leadership is read from
members 2 and 3 only: a stopped member's view lags, and member 1 still reports a
retired replica of group 2.

**Threads and bounds.** Reported, deciding nothing: each process's thread count
once a minute, its slope, and its correlation with resident memory. A series
that grows by the rule is growing even if heap in use stays level and the growth
goes with threads. The report then names the bound, from the source (the
connection count is derived from constants, not measured, and is compared with
the highest thread count seen):

| what | bound |
| --- | --- |
| server connection threads | 4096 (`EFS_SERVER_MAX_CONNS`), 1 MiB stack each |
| connections one server can receive here | about 272: 2 mounts × 64 + 4 servers × 36 (derived) |
| per connection thread buffers | payload and reply, at most 1 MiB each, freed when the thread ends |
| allocator arenas | 8 (`EFSD_MALLOC_ARENAS`); own mappings from 256 KiB |
| idle peer connections | closed after 30 s; `malloc_trim` every 15 s |

**Why 12.5 h and not 4.** The rule reads slopes per hour, so what it can tell
apart is set by hours more than by the number of stops. With the same thresholds,
a flat series of 10 minute noise 1.1 MiB is called flat in 12 % of simulated 4 h
runs, 91 % at 10 h and 99.4 % at 12.5 h; six independent such series would all be
flat about never, 55 % and 96 % of the time. At one stop every 20 minutes the
0.5 MiB/h threshold is 0.17 MiB per stop. Simulated as a step at every stop,
1000 trials, 12.5 h (both simulations:
`python3 scripts/evidence/k183/judge.py --power`):

| 10 minute noise MiB | no step: flat | 0.17 MiB per stop | 0.33 per stop: growing | 0.50 per stop: growing |
| --- | --- | --- | --- | --- |
| 0.7 | 100 % | 81 % undecided | 100 % | 100 % |
| 1.1 | 99 % | 81 % undecided | 100 % | 100 % |
| 2.8 | 48 % | 85 % undecided | 52 % | 83 % |

So this run tells growth of a third of a MiB per stop from none on a series with
noise up to 1.1 MiB, over 32 stops after warm-up; half that is on the threshold
and usually undecided; a noisy series can come out undecided.

The soak ends with its old RSS rule, which has no window long enough between
stops and fails the soak after the load has ended; `judge.py` reads the load
only. Cleanup: the soak stops its own processes; then remove `~/efs-s8`.

**Smoke before the launch** (same files and binaries, 22:07–22:25Z):
`K183_STOP_EVERY=60`, 0.25 h. 14 of 14 stops completed (members 1 and 4, 3
`SIGKILL` each), each rejoined in 5.2–7.3 s; 4109 rename/delete cycles, none
failed (median 0.07 s, longest 2.0 s); both verifies passed; no swap. After the
first stop of member 1, member 3 led both groups, with leader and term unchanged
through the other 13 stops and no `low_capacity` or `capacity_stepdowns`.
`judge.py`'s stop conditions, applied with a 2 minute warm-up, reported only the
load length and the stop count. The only soak failure was the old RSS rule's
NOTRUN after the load. `raft.log` on member 2 grew about 220 MiB/h. The failed
rename/delete path did not run here; it was exercised once with a stubbed
command. Evidence: `/Users/mike/efs-artifacts/k183-stop-20261127/`,
`SHA256SUMS.smoke` (73 files), sha256
`eaea866d31fb26bee5c7fb52a36e103d769bb05076abbab2faad71f41f969159`.

"Bounded" means: after warm-up, no never-stopped server series grew by 0.5 MiB/h
or more while members 1 and 4 were stopped and restarted every 20 minutes. It
says nothing about members that were stopped, about stops of other members, or
about a slower leak.

## K183 stop run: result

**Verdict: BOUNDED** by the rule above, for members 2, 3 and 5 while members 1
and 4 were stopped and restarted. All six judged series are flat and no run
condition failed. **Every stop took away a follower:** member 2 led group 0 and
member 3 led group 2 at term 1 for the whole load, so no election happened.

**Run.** As the rule states, on intel1. Binaries as listed there; the driver on
the host was `run.py` `773e643f…`. Load ran 22:29:14–10:59:14Z (Nov 27–28); the
process ended at 11:01:30Z with rc 1. Judged with
[`judge.py`](../../../scripts/evidence/k183/judge.py), unchanged since the
commit of the rule (`76ea0a8a2`).

**What the calls did.** 37 of 37 stops completed (19 `SIGTERM`, 18 `SIGKILL`),
32 of them after the warm-up, each rejoined 5.4–11.1 s after it began (median
7.4). 359,552 `fsync` and 44,945 append-plus-`fsync` acknowledgements; 178,664
cycles of create, write, `fsync`, `rename`, read back and `unlink`, no
`rename-delete-error`; all 51 full read-back verifies passed, the last after the
load. No mount log names a failed call.

- Longest wait of a writer between two acknowledgements, outside the verifies
  (which pause the writers for 52–66 s): 7.6 s and 6.6 s for the two append
  writers at 08:38:26–08:38:33Z, load hour 10.15, with no member stopped. The
  `raft.log` rotation on members 2, 3 and 4 was seen between the samples of
  08:38:07 and 08:39:07; the two coincide, the cause is not shown. No other
  writer wait passed 4.1 s, at stops or between them. The rename/`unlink` lane
  records no time per cycle.
- 26 management commands returned 1, each at a stop of member 1 or 4: 8 `status`
  calls that reported that member unreachable, and 18 `sync-status` calls after
  a `SIGKILL` restart that reported recovery still running (`failures=0`,
  `missing=0`, `unrecoverable=0`).
- The rc 1 is the soak's old RSS rule, its last step: 7 windows above 5 %
  (5.1–12.2 %; member 2 three, member 5 two, members 1 and 3 one each), 343
  passed, 217 had too little uninterrupted load to run. The rule text above
  expected it to find no long enough window at all; it found 350.

MiB/h with 95 % interval, load hours 2–12.5. Resident levels are medians of load
hours 2–3 and 11.5–12.5; "across its rotation" is the median of the 30 minutes
after minus the 30 minutes before (5 left out on each side).

| server | resident: whole | resident: late half | heap: whole | heap: late half | resident MiB, first → last | resident across its rotation, MiB | verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2 | +0.10 [+0.01, +0.18] | +0.13 [-0.07, +0.33] | -0.02 [-0.06, +0.02] | -0.01 [-0.15, +0.13] | 59.8 → 60.8 | +0.8 | flat |
| 3 | +0.17 [+0.09, +0.25] | +0.30 [+0.05, +0.56] | +0.03 [-0.00, +0.06] | +0.03 [-0.07, +0.13] | 52.7 → 54.6 | -0.1 | flat |
| 5 (no Raft group) | -0.12 [-0.18, -0.07] | -0.12 [-0.27, +0.03] | -0.03 [-0.09, +0.03] | +0.07 [-0.09, +0.22] | 23.6 → 22.4 | - | flat |

- **Closest to the limit: member 3**, flat only by the second clause (late-half
  upper bound 0.56; whole-window upper bound 0.25 under 0.5), with both resident
  lower bounds above zero. Its 10 minute medians stayed at 52.0–54.3 MiB from
  hour 3 to 11.8, then read 55.0, 54.9, 55.3 and 56.8 in the last 40 minutes.
  Heap in use stayed at 37–38 MiB there; the allocator's arenas were 1–3 MiB
  larger than just before (about 27, then 28–30). The cause is not identified and
  the run ends too soon to show whether it stays.
- Highest single resident sample in the load: 81.8 MiB (member 2), 69.4 (member
  3), 24.5 (member 5). No judged server had anything swapped out (the host has
  no swap).
- **Threads:** highest counts 91, 97 and 66 on members 2, 3 and 5, against the
  derived bound of about 272 connections; slopes -0.91, -1.12 and -0.82 an hour.
  Resident memory correlates with thread count only on member 5 (r +0.88, both
  drifting down).
- **`raft.log` rotations, load hours:** member 1 at 7.23, members 2, 3 and 4 at
  10.16; member 5 did not rotate. No fall of 5 MiB or more at a rotation.
- **Members 1 and 4 are not judged.** 20 and 19 processes; no sample of any of
  them passed 43.8 MiB (member 1) or 48.6 MiB (member 4). Their last processes
  peaked at 38.5 and 34.8.
- Post hoc, deciding nothing
  ([`events.py`](../../../scripts/evidence/k183/events.py)): with windows from
  10 s before each stop to 120 s after it ends, one window of one server rose
  5 MiB or more (member 2, +5.7, threads 81 → 77). All windows together grew
  +15.6 MiB (+2.8 MiB/h) and the time between them -8.3; with the windows moved
  into quiet time the same split gives -20.2 and +27.5. No growth tied to the
  stops shows above that noise.

**Mounts (decide nothing).**

| mount | resident MiB | judge, resident / heap in use |
| --- | --- | --- |
| 0 | hour 2–3 median 295, up about 29 an hour to a peak of 478 at hour 9.1, down to 265 within a minute, 342 at the end | undecided / undecided |
| 1 | 197 → 203, one smooth rise | growing (+0.61 MiB/h) / flat (+0.24) |

- At mount 0's fall, heap in use went from 433 to 190 MiB (`mmap`ped part
  398 → 183). The no-stop run's mount 0 fell at the same load hour, from 474 to
  263, with the same `mmap`ped sizes. An observation only: the owner of the
  allocation and what releases it are still not identified.
- Mount memory is not shown bounded.

**What this does not show.** A leadership change or a stop of a leader (the
earlier 4 hour runs grew by about 8 MiB on a member that gained leadership, and
neither 12.5 h run had an election after its
warm-up); the stopped members over a long life; stops
of members 2, 3 or 5; growth slower than 0.5 MiB/h, or about a sixth of a MiB
per stop; RDMA; more than one host; power loss. Differences from the no-stop run
are not effects of the stops: host, compiler and C library differ too.

**Seen, not examined:** `telemetry: overflow` is printed over and over (609,620
lines on member 2, whose counter reached 13); members 2 and 3 logged about 90
`segment-rebuild: … audit probe failed` lines each; member 3 logged two rebuild
`PUT failed` lines for member 4, at the instants of two of its stops.

Evidence: `intel1:/home/maik/efs-artifacts/k183-stop-20261127/` and, on the Mac,
`/Users/mike/efs-artifacts/k183-stop-20261127/`; `SHA256SUMS.stops` (759 files:
`stops/`, the `smoke/` run, build log, console, command and exit files),
verified on the Mac, its own sha256
`307774247963f1f079160cbb0341e5031a982032a37f4f87ccd4676417d95df4`. Member
stores and the build tree are not kept.

```bash
python3 scripts/evidence/k183/judge.py --stops 1,4 /Users/mike/efs-artifacts/k183-stop-20261127/stops
```

```bash
python3 scripts/evidence/k183/events.py /Users/mike/efs-artifacts/k183-stop-20261127/stops
```

## Replacing the soak's memory rule (note for the soak's owner)

Done on Nov 28, with differences from this note:
[the rule as built](soak-memory-rule-20261128.md).

Coordinator's decision (Nov 28): the two-sample rule gives way to the judge's
rule inside the soak. No soak file was edited. This supersedes the earlier
[proposed criterion](#proposed-criterion-for-the-soaks-owner-no-soak-file-was-edited).

**Change.** In `scripts/soak.py`, `Soak.plateau()` stops calling
`rss_plateau.assess_points()` on each `rss-quiet-*.txt` window (120 s warm-up,
at least 360 s, last-third growth at most 5 % of peak) and judges instead each
process instance with `judge()` and `overall()` of
[`judge.py`](../../../scripts/evidence/k183/judge.py), on the 10 s `VmRSS`
samples the soak already records.

| Item | Value (`judge.py`) |
| --- | --- |
| Series | `VmRSS` of one `efsd` process, never across a restart; medians of 10 minutes (`BLOCK` 600 s) |
| Warm-up | 2 h of load (`WARM`) |
| Fits | all blocks after warm-up, and their second half; 95 % intervals from `scripts/evidence/s8/slopes.py` `fit()` |
| Flat | late-half upper bound under 0.5 MiB/h (`LIMIT`), or whole upper under 0.5 and late upper under 1.0 |
| Growing | late-half lower bound above 0.5, or whole lower above 0.5 and late lower above 0 |
| Verdict | any process growing: FAIL; every required process flat: PASS; anything else: NOTRUN for memory |
| Inputs that void a process | over 10 % of samples missing; 1 MiB or more swapped out (the soak must start recording `VmSwap`) |

Not carried over: the heap in use series (needs the preloaded `heapstat.so`) and
the `raft.log` rotation test (needs the log's inode sampled; without it, a
server whose memory fell by 5 MiB or more at a rotation could be judged wrongly).
Leadership stability was a condition of the evidence runs, not part of the
rule. Mounts are not judged (own row).

**What it can decide in a 4 hour run: little.** Simulated, 1000 trials, one
process that lives the whole 4 h, 10 minute noise 0.7 / 1.1 / 2.8 MiB:

| Warm-up | A flat series is called flat | 1 MiB/h is called growing | 3 MiB/h is called growing | A flat series is called growing |
| --- | --- | --- | --- | --- |
| 2 h | 17 / 12 / 9 % | 18 / 12 / 8 % | 75 / 48 / 18 % | 4 / 5 / 6 % |
| 1 h | 38 / 23 / 14 % | 37 / 23 / 13 % | 97 / 81 / 32 % | 3 / 5 / 8 % |

The table, from the repository root (the 12.5 h shares below come from
`python3 scripts/evidence/k183/judge.py --power`). Each line prints warm-up,
noise, then the four columns:

```bash
python3 - <<'PY'
import sys; sys.path.insert(0, 'scripts/evidence/k183')
import judge as J
for warm in (2, 1):
    for sd in (.7, 1.1, 2.8):
        got = lambda k, want: sum(J.judge(J.series(lambda t: k * t, sd, s, 4), 0, 4 * 3600, None, warm * 3600)['verdict'] == want for s in range(1000)) / 1000
        print(warm, sd, got(0, 'flat'), got(1, 'growing'), got(3, 'growing'), got(0, 'growing'))
PY
```

For 12.5 h and 2 h warm-up the first column is 100 / 99 / 48 %. So in the 4 hour
endurance run it would answer NOTRUN for memory most of the time, and the
members that are stopped (instances of 51–182 minutes in the earlier runs) are
shorter still. It also calls about one flat series in twenty growing, and a run
judges several. **A leader stop therefore cannot be judged for memory by this
rule in a 4 hour run**: the soak can exercise it, but the verdict needs a longer
run or another criterion. The earlier runs showed a step of about 8 MiB on a
member that gained leadership; inside a short window such a step reads as growth.

## Proposed row text (for the coordinator; no row file was edited)

> **The 4 hour endurance soak fails its memory plateau rule (18 of 97
> windows).** Read by instance (Nov 27): the rule compares two 10 s samples whose
> noise exceeds its 5 % threshold, and it allows a steady 23–85 MiB/h on a
> member. A diagnostic 4 h run (`0b2c6c583`, `--schedule-scale 4`) failed it
> again (10 of 105 windows, instances 51–182 minutes old). By rules fixed before
> that run, neither a leak nor a faulty rule is shown: member 5 is below
> 2 MiB/h (+1.0), members 1–4 and both mounts are unresolved (longest instances
> +2.6 to +7.6 MiB/h), none meets the leak definition. Members 3 and 4 step by
> about 8 MiB on gaining leadership; mount growth is mostly one step inside a
> 96 MiB mapping. A 65 minute
> heap profile showed no server growth. Two 12.5 h runs on
> `42923e467`, each with rules fixed before it, judged `efsd` memory **bounded**
> (every judged resident and heap series under 0.5 MiB/h): with no server
> stopped, all five servers (amd); with members 1 and 4 stopped in turn, 37
> stops, the never-stopped members 2, 3 and 5 (intel1). Member 3's late-half
> resident slope is above zero in both (lower bounds +0.02 and +0.05 MiB/h), so
> 12.5 h does not show that it levels off. Not shown: a leadership
> change (no election after warm-up in either run; the 4 hour runs stepped about
> 8 MiB on one),
> the stopped members over a long life, RDMA, more than one host. Mount memory is
> not shown bounded: in both runs mount 0 rose to about 475 MiB and fell to about
> 265 at load hour 9.1; mount 1 rose throughout (+3.0 and +0.61 MiB/h). Owed: the
> mounts' growth, a run or an accepted gap for leadership changes, and the owner's
> decision on the soak rule. Blocks alpha: yes, until the owner decides those
> three.

## Not run, limitations

- No 4 hour RDMA run. The second 4 hour run is one diagnostic run on different
  source, not the gate schedule.
- One physical host: no real network, no power loss (SIGKILL only).
- No full gate suite and no `qualify.py` gates.
- In the 4 hour runs no heap profile was taken and no allocation named; the
  later K183 profile and 12.5 h runs are in their own sections.
- Python 3.14's forkserver default caused no failure in these runs.

## Evidence

Raw output is outside Git, 168 MB, in two copies:
`amd:/home/maik/efs-artifacts/s8-20261127/` and, on the Mac,
`/Users/mike/efs-artifacts/s8-20261127/`. `SHA256SUMS` there lists 184 files,
verified on both; its own sha256 is
`44a72e3759878528e15adfe27748e35c94fc24c3692551aa44ff7338ca5c6e2b`.

It holds `build.log`, `binaries.txt`, the three scripts as run, `rdma-tests/`,
`rxe0-link.txt`, and per soak run (`run15`, `run4h`, `run15rdma`) the command,
preflight, console, sampler output, `result.json`, `plateau.json`,
`timeline.jsonl`, the RSS windows and the member and mount logs.
`run4h/store-inventory.txt` records the store and `raft.log` sizes. Member
stores and the build tree were not kept: `~/efs-s8` was removed after the runs;
the commit and the commands above recreate them.

**Second run**, same two locations: `run4hs4/` and `run4hs4-extra/` (build log,
binary hashes, `sample10.py` as run, `samples10.jsonl`, `mappings.jsonl`,
`raft-status.txt`, the empty `errors.log`, `store-inventory.txt`).
`run4hs4-extra/SHA256SUMS.run4hs4` lists 55 files, verified on both; its own
sha256 is `8e3a860d3f08037592815c407bc7674c180307d1ff0d8898207cae3bbde50497`.
The first run's `SHA256SUMS` is unchanged. With `D` the evidence directory
(Python 3.10 or later):

```bash
python3 scripts/evidence/s8/slopes.py D/run4hs4/out D/run4hs4-extra/samples10.jsonl
```

```bash
PYTHONDONTWRITEBYTECODE=1 python3 scripts/evidence/s8/detail.py D
```
