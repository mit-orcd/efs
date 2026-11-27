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
The sampler's longer series (one reading per 300 s) do not show a settled size.
Members 6 and 7, never restarted after their addition, rose from 18.4 to
24.4 MiB and from 16.9 to 23.8 MiB, with dips on the way, and were at their
highest reading when the run ended. So was every mount instance that ran more
than 45 minutes, at 179–190 MiB. Successive instances ended within 12 MiB of
each other, but this data neither shows unbounded growth nor rules out
continued growth. The
[batch S soak](batch-s-soak-20261109.md) (another harness, four hosts) saw 12
windows of 5.3–14.7 % fail a 5 % last-third rule and reported them without
gating on them; `soak.py` gates on them. My judgment: with this rule and
workload, a candidate 4 hour soak is likely to fail the same way.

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
RSS. Members 5–7, with an empty Raft log, stayed at 19–25 MiB. A restart spike
that grows with `raft.log` would fit, but this is a correlation only; nothing
measured when the peak occurred.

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
   miss)`:** 225 lines across the mounts, spread evenly over the run, against
   one in the 15 minute run. No operation failed. Not investigated.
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

## Proposed row text (for the coordinator; no row file was edited)

> **4 h endurance soak fails the RSS plateau rule (rehearsal, Nov 27,
> `ced200c52`, amd, TCP).** All 33 events and 17 verifies passed; 18 of 97
> assessed RSS windows grew 5.0–17.5 % (1.0–5.1 MiB) in their last third on
> processes of 19–89 MiB peak. Open: decide before the candidate soak whether
> this is product growth to fix or whether the rule is wrong for processes this
> small. Blocks alpha: yes if run SK keeps the rule. Evidence:
> `docs/status/2026-11/soak-rehearsal-amd-20261127.md`.

## Not run, limitations

- No second 4 hour run, and no 4 hour RDMA run.
- One physical host: no real network, no power loss (SIGKILL only).
- No full gate suite and no `qualify.py` gates.
- No longer-run memory attribution (no heap profile) for the plateau failure.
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
