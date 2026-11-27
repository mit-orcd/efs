# 4 hour TCP endurance soak rehearsal on amd (Nov 27)

**Verdict: FAIL** on `ced200c52d06551e1ecadcca0118b174cb54e2d4`. The only
failed check is the RSS memory plateau at the end of the run (18 of 97
assessed windows above 5 %). Every scheduled event ran and all 17 read-back
verifies passed. The 15 minute TCP rehearsal before it passed. The RDMA probe
over soft RoCE is in [its own section](#rdma-over-soft-roce-rxe0).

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

### Proposed criterion (for the coordinator; no soak file was edited)

1. **Gate on long-lived instances, in MiB, not on a percentage of two samples:**
   for each instance that has two complete 30 minute blocks after age 60 minutes
   (the script accepts a last block up to 30 s short), compare the blocks'
   `VmRSS` medians; FAIL if one exceeds the one before it by more than 2 MiB. A
   role without such an instance is NOTRUN, and an endurance PASS needs
   every member and mount role covered.
2. **Keep a ceiling on every instance:** `VmHWM` within the D4 bounds (member
   2048 MiB, mount 1024 MiB). This run's largest: 140 and 192 MiB. These bounds
   are loose.
3. **Keep the per-window rows in `plateau.json`, not gating.**

**Known weakness:** a leadership gain after age 60 minutes (median step
+6.7 MiB above) would fail item 1 without any leak. If the second run shows such
steps, require the rise in two consecutive intervals, which needs instances of
150 minutes.

Under it this run is **NOTRUN, not PASS**: both mounts (+0.5 and +0.7 MiB per
30 minutes) and member 6 (+1.0, +0.6) meet it; members 1–5 and 7 have no such
instance. Limits: I chose the 2 MiB after seeing this data, so this run does not
validate it; drift below about 4 MiB/h (about 100 MiB a day) passes; and the
default schedule never gives members 1–5 such an instance, so adopting it needs a
schedule change by the soak's owner or a separate run. I do not propose a floor
or estimator change to the present rule: any floor above 5.1 MiB would pass this
run only because it is fitted to it.

### Second run: needed, as a diagnostic

Members 1–5 need instances far longer than 50 minutes to show whether they
level off. `--schedule-scale 4` gives that without a soak edit. **It is not the
gate schedule:** members 6 and 7 are never added, and it has five clean stops
(at 40, 80, 120, 160 and 200 minutes: members 5, 3, 2, 1, 4), one member SIGKILL
(member 5, 232 minutes) and one client restart (mount 0, 236 minutes). Each of
members 1–5 and both mounts then has an instance long enough for criterion 1.
The present per-window rule may still report FAIL.

```bash
screen -dmS s8-run4hs4 bash ~/efs-artifacts/s8-20261127/run.sh run4hs4 SOURCE_SHA 30 --hours 4 --profile endurance --schedule-scale 4
```

```bash
python3 ~/efs-s8/src/scripts/evidence/measurement/rss_mappings_sample.py "$HOME/efs-s8/run4hs4/w" "$HOME/efs-artifacts/s8-20261127/run4hs4-mappings.jsonl" 30
```

Prerequisites, build and cleanup are as for the first run; stop the sampler by
its exact PID (not tried on `amd` yet). A work directory kept
after a FAIL must be removed by hand.

It must record what the first did not:

- per-instance anonymous and file-backed memory, large anonymous mappings,
  thread stacks, and thread and socket counts, which test the thread
  explanation (the second command, split afterwards with
  `rss_mappings_split.py`). The first run already has 10 s `VmRSS` per instance
  in `timeline.jsonl`;
- `efs-mgmt raft-status` of every member every few minutes, to date leader
  changes and snapshots (needs a few lines in `sample.sh`, not yet written);
- malloc statistics: **the build has none** (only a comment about `malloc_info`
  in `src/server/efsd.c`). The
  [Oct 25 study](../2026-10/efsd-rss-plateau-20261025.md) used an out-of-tree
  patch; use one only if anonymous arena memory is what grows, because it changes
  the tested binary.

## Proposed row text (for the coordinator; no row file was edited)

> **The 4 hour endurance soak fails its memory plateau rule (18 of 97
> windows).** Read by instance (Nov 27): not an early warm-up effect alone (7
> failures at 20 minutes of age or more); the rule compares two 10 s samples
> whose noise exceeds its 5 % threshold, and its threshold allows a steady
> 23–85 MiB/h on a member. Members 1–5 grow 4–24 MiB/h inside instances that never
> live past 50 minutes, so a leak is neither shown nor excluded; short-term
> movement follows the thread count (0.2 MiB per thread) and part of the growth
> coincides with gaining Raft leadership. `raft.log` cannot reach a steady size in 4 h
> (first rotation computed at 8–12.5 h). Owed: a diagnostic 4 h run with
> `--schedule-scale 4` and mapping samples, then a rule decision. Blocks alpha:
> yes.

## Not run, limitations

- No second 4 hour run, and no 4 hour RDMA run.
- One physical host: no real network, no power loss (SIGKILL only).
- No full gate suite and no `qualify.py` gates.
- No longer-run memory attribution (no heap profile) for the plateau failure;
  the second run proposed above has not been run.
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
