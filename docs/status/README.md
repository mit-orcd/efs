# Project status — work queue and evidence

Use this landing page for routes. Exact source, build identity, failures and
owed gates belong to the linked owner; dated checkpoints are not live inventories.

Repository artifact policy: [December cleanup audit](../../results/raw-artifact-cleanup-20261201.md) records removed raw captures and historical recovery paths; existing verdicts are unchanged.

## Start here

| Need | Read |
| --- | --- |
| Ordered work and unresolved findings | [Work queue](work-queue.md) |
| Execution handoff and scope caveats | [Handoff](in-flight.md) |
| Architecture and decisions | [Decision register](decisions.md), [specification review](spec-implementation.md) |
| Feature, platform or test evidence | [Complete catalog](catalog.md) |
| Earlier source-specific index narratives | [Preserved checkpoints and owners](catalog.md#preserved-status-index-checkpoints) |
| Dated waves and task chronology | [November ledger](2026-11/ledger.md), [October ledger](2026-10/ledger.md) |
| Superseded records | [Status archive](archive/README.md), [project archive](../archive/README.md) |
| Rare defects parked for alpha | [Known errors](known-errors.md) |

## Alpha 1.1 profiling follow-up

[K345 commit path](2026-12/k345-commit-path-20261212.md), Dec 12: design study from source, NOTRUN: nine metadata commits between another mount's `stat()` of a file held open and its answer; options to cut them and to reorder the recall queue, nothing built. [K329 cause](2026-12/k329-cause-20261211.md), Dec 11: `stat()` of a file another mount holds open returns `EIO`, `EBUSY` or the right size late under a slow disk; two causes fixed, at VERIFY; the slow rights change is not. [K236 verification](2026-12/k236-verify-20261211.md), Dec 11, devel `410ad5d4d`: PASS for write order and visibility between mounts (reproducer red on `a79d5ba04`, 0 wrong of 400 on devel); FAIL on a loaded amd for `stat()` beside another mount's create load: late, and 3 times `EIO` or `EBUSY`. Not seen on fcstor005. Row state not changed. [K301 fix](2026-12/k301-wake-on-release-20261211.md), Dec 11: `chmod()` right after `close()` 39 to 19 ms and 6 to 3 commits on intel2 (`utimensat()`, `rename()`, `unlink()` about 20 ms less); VERIFY, K301 stays OPEN (settled file 10.5 ms). Second change (`f404869db`): three RPCs fewer per call (`chmod()` 15 to 12, settled 11), time unchanged; VERIFY. [K208 design and build](2026-12/k208-design-20261211.md), Dec 11: devel `72f2d77bc` returns `EIO` from `pwrite()` after 30 s beside another mount's `ftruncate()` storm; the fix is built on its branch, reviewed, and passes the gates on `456738f9f`, awaiting merge; a wait of up to 1.6 s is left on a lane in the other metadata group. [Step 1 gate](2026-12/k208-gate-20261211.md). [K298 fix](2026-12/k298-barrier-cancel-ebusy-20261211.md), Dec 11: `ftruncate()` returned `EBUSY` for an applied truncate when the barrier cancel met an election; VERIFY. [K294 cause](2026-12/k294-cause-20261210.md), Dec 10: published limit P25, kept as is (D103); the full quota plays no part. [K296 rights holder](2026-12/k296-rights-holder-20261210.md), Dec 10: `efs-mgmt raft-rights-holder` names the session to fence; VERIFY. [K282 truncate sweep round time](2026-12/k282-round-time-20261210.md), Dec 10: a 64-lane sweep round in 6 log entries, not 129; `ftruncate()` EBUSY 5 of 8 clusters on devel, 0 of 8 with the change; landed in wave 371 (format change: fresh clusters only). [Metadata round counts](2026-12/metadata-rounds-20261210.md), Dec 10, for K275/K276/K279: a `rename()` waits for 3 sequential commits, 8 across groups with split leaders; eight clients are not serialized by a lock on a loopback cluster. Investigation only; ORCD not run. [December 8 hot-path register and four-worker trace review](../../results/stage3/orcd-latency-20261208.md) tracks rename, transaction resolve, attributes, sequential I/O and RDMA delivery (K275–K279 and existing owners). [December 7 ORCD profiles](../../results/stage3/orcd-read-write-profile-20261207.md) give the earlier GETATTR, fragment and publication baselines (K269–K271). Both reports distinguish performance observations from release qualification. [December 9 four-session review](../../results/stage3/orcd-ack-publication-20261209.md) records the rename ACK wait, clean timestamp controls, publication validation cost and outstanding measurements. The [mounted rename recovery report](../../results/stage3/rename-visibility-recovery-20261209.md) covers committed-name visibility through server restart. [Design](2026-12/rename-forward-batch-design-20261210.md) for one forward per group (not built). [K255 packer pause at a full member](2026-12/k255-packer-full-pause-20261210.md), Dec 10: `close()` of a new file returned `ENOSPC` after 30 s while the packer sat out its failure pause; fixed in wave 369. A natural stall on a disk was not reproduced. [K335 design](2026-12/k335-design-20261211.md), Dec 11: VERIFY; ftruncate() beside another mount's pinned write or open append waits instead of EBUSY at 8 s; unit and mounted cells pass on xorinox, appender cases NOTRUN mounted.

The [December 9 K274 and K275 review](../../results/stage3/k274-k275-sol-review-20261209.md) records the independent rewrite benchmark, focused integration tests and rename wait breakdown.

## Current-design performance investigation

[General filesystem performance proposal](current-design-performance.md): dirty-cache
waits and durability-path investigation authorized; findings require review before
product changes. No database-specific optimization or Alpha 1.1 features. New runtime
and implementation gates NOTRUN; historical evidence and durability preserved.

[K260 dirty-cache insertion](k/K260.md) and [K261 PUT ticket admission](k/K261.md)
remain open Alpha 1.1 blockers under [D95](decisions.md#d95--k260-k261-and-k274-move-to-alpha-11-user-dec-9).
[K274](k/K274.md) is fixed on devel by `d7548d0e6`. Its [Dec 9 gate](2026-12/k274-gate-20261209.md)
compared `09bb6f909` with `6288972af` and passed the exercised cases. Shared `mmap`/`msync`, the
lazy entry meeting `O_APPEND`, and the ENOSPC byte rule were not run. [K284](k/K284.md)
tracks the read error after a refused flush and remains an Alpha 1.0 blocker under
[D96](decisions.md#d96--k284-blocks-alpha-10-user-dec-9).

[alpha-1.1 merge gate](2026-12/alpha11-gate-20261208.md) at `09bd57a55`, Dec 8: PASS for K238, K263 2a, K264, K267 and K270 (one test-only TSan red); merged in wave 339. [Second gate](2026-12/alpha11-gate-2-20261208.md) at `4ac2c10bf` (K263 2c+2d, K267 torn copies, K270 test): PASS, merged in wave 341.

## Alpha 1.1 planning

[Architectural consolidation](alpha-1.1-consolidation.md) now includes a
[compact-span gate proposal and summary](alpha-1.1-compact-span-gate.md).
Proposal only: product implementation and runtime qualification remain NOTRUN.
This Alpha 1.1 proposal does not change Alpha 1.0 release verdicts.
User-directed **Alpha 1.1 blockers**, all OPEN: [K257 rolling uploads](k/K257.md),
[K258 per-inode dirty discovery](k/K258.md), and [K259 shorter snapshot locks](k/K259.md).
Their pages contain implementation instructions and mandatory evidence gates:
shared measurement first, coding held for K236/K171/K252 Alpha 1.0 integration (D89).
D88 bench ownership and baseline requirements are included; measurement owner unassigned.
[K257 gate and re-gate](k/K257.md#re-gate-of-the-combined-head-december-8) (Dec 8): `fsync()` not slower; mode 10 of its unit test is flaky; stays OPEN.

## Current

One row per effort; the owner supplies the exact-source verdict and remaining
gates. This is a bounded view, not an exhaustive open-work register: the queue,
K register, catalog and ledgers above retain the other efforts.

[K300 VERIFY and K342 findings](2026-12/k300-k342-seven-mounts-20261212.md), Dec 12: RDMA seven mounts 18 of 18 on devel against 2 failures of 12 before K256. [K256/K300 leader cost](2026-12/k256-leader-cost-20261211.md), Dec 11: the leader re-sent its unanswered batch on every proposal; fix on `claude/quirky-noether-bde701`: create-rate bar PASS on intel1, K300 bar FAIL (noisy host: 4 of 6 and 1 of 4 on the fix, 0 of 6 and 0 of 4 on devel); slow unit commits wait on the same thing on both builds (K342 is its own row). [K300 findings](2026-12/k300-findings-20261211.md), Dec 11: no stalled call; when one member leads both metadata groups the two directory tests run at their limits. Forced, devel: 4 red of 6 with that placement, 0 of 6 without. No fix yet. [Candidate 3, TCP half](2026-12/candidate-3-tcp-20261210.md) at `2e855776f`, Dec 10: FAIL, 181 PASS, 9 FAIL, 31 NOTRUN of 221 rows; new: `ftruncate()` returned `EBUSY` across a clean leader stop in the soak ([K298](k/K298.md)). [Combined with RDMA](2026-12/candidate-3-combined-20261211.md): FAIL, 208 PASS, 10 FAIL, 3 NOTRUN; 118 rows can move to VERIFIED. [Soak rerun](2026-12/candidate-3-soak-rerun-20261211.md), Dec 11: the same `EBUSY` again, without the K298 fix. [K171 rule B fix evidence](2026-12/k171-rule-b-fix-20261207.md): built on `claude/k171-rule-b`, scoped checks PASS; VERIFY and landing owed to the coordinator. [K291 stop during start-up](2026-12/k291-startup-stop-20261210.md), Dec 10: VERIFY on `claude/k291-startup-stop`; landing owed to the coordinator. [K297 reclaim against a recovery proof](2026-12/k297-reclaim-proof-20261210.md), Dec 10: VERIFY on `claude/k297-reclaim-proof-777cb4`. [K186 large read() beside a truncate](2026-12/k186-design-20261211.md), Dec 10: published limit P30 (D106), no code. [K283 batched re-drive](2026-12/k283-resolve-batch-20261211.md), Dec 11: `ftruncate()`/`chmod()`/`utimens()` behind an unretired publication return 0, were `EIO`; VERIFY, not merged. [Shared state written per call](2026-12/global-atomics-inventory-20261211.md), Dec 11: 19 findings from reading, draft rows for alpha 1.1, not numbered. [K268 member stop beside a hung leader](2026-12/k268-stop-forward-20261211.md), Dec 11: 29.5 s to about 2 s. [K268 on the inode forward path](2026-12/k268-inode-forward-20261211.md), Dec 11: 30 s to about 2 s with six members; latency unchanged within run-to-run spread.

[K129 dead appender's effects](2026-12/k129-dead-appender-effects-20261211.md), Dec 11, intel1: measured 20/20 per effect; another mount's `stat()`/`open()` EIO after 30 s when the dead writer had the file alone; a `pwrite()`+`fsync()` returning 0 whose bytes stay hidden until the fence ([K338](k/K338.md)). [K333 admission queue](2026-12/k333-admission-queue-20261211.md), Dec 11: VERIFY. A write() that fits beside the head of the buffer pool's admission queue no longer waits behind it; 16 writers on one mount 237 and 200 MB/s before, 394 and 505 after (fcstor004), and K332's second uploads fall from 12% to about 0.1%. [K261 one session proof per ticket batch](2026-12/k261-one-proof-20261207.md) and [K260 step 1, lent publication slot](2026-12/k260-lent-slot-20261208.md): code kept as bundles ([ledger 20261209-101](2026-11/ledger/20261209-101-branch-bundles.md)); each moved the wait without a write() or dd gain. [K261 forwarded ticket check, design](2026-12/k261-ticket-check-design-20261211.md) (Dec 11, for review, nothing built): batch the checks per lane leader; most of a forwarded check is a wait for 2 peer connections. Measured again with K333 in: still first (16 mounts about 215 MB/s, 520 with the check taken away; more upload threads gain nothing). Built, at VERIFY: 16 mounts 346 to 497 MB/s, no check refused for lack of a connection. Step 1 measurements: 16 writers on one mount wait in write() for their turn in the buffer pool's admission queue while the pool is nearly empty (not the check); the 16-mount refusals are timeouts of that connection queue; the extra PUTs are half-written chunks uploaded twice. [K338 hidden write, fixed](2026-12/k338-hidden-write-fix-20261211.md), Dec 11, amd: a `pwrite()` past another mount's open append reservation now waits like an even block; healthy appender 0 of 500 hidden (unfixed 8 of 500 on nuc, 12 of 250 on amd), no new path for ordinary writes (probe 0 of 4 workloads), K211/K190 cells green; VERIFY, not merged.

[K260 buffer stages](2026-12/k260-buffer-stages-20261208.md): measured on devel 5eea08287; about 3 s of a 17.5 s 10 GiB write has no upload while a large REPORT is out, and 32 uploads at 5.4 ms bound the rest. [K264 built and K265 demand-fetch split](2026-12/k265-demand-fetch-20261208.md): aligned lanes fixed on alpha-1.1; at 32 readers queue wait and a 128 MiB cache body budget limit the rate; no product change for K265. Product change: [K260 64 uploads](2026-12/k260-uploads-64-20261208.md): VERIFY. 10 GiB RDMA write 14% (3 members) and 18% (4) faster, 1 MiB random 9% faster; first 4 KiB random pass 2-3% slower, accepted by the user with the memory cost. K260 stays OPEN.

[K111 test driver deadlock fix](2026-12/k111-driver-deadlock-20261207.md): test only, 5-member half PASS 3/3; VERIFY and landing owed to the coordinator.

[K272 O_APPEND beside unpublished pwrite()s](2026-12/k272-append-second-fd-20261207.md): fix on `claude/infallible-gates-53156a`; VERIFY and landing owed to the coordinator; a separate refused-REPORT defect found, not fixed.

[K273 write() past an unpublished O_APPEND write()](2026-12/k273-write-past-append-20261208.md): fix on `claude/k273-refused-report`; VERIFY and landing owed to the coordinator. [K289 first mount of a new cluster](2026-12/k289-first-mount-20261209.md): fix on `claude/agitated-antonelli-dace6f`; VERIFY and landing owed to the coordinator. [unlink() of a symlink during another mount's rename()](2026-12/symlink-unlink-after-rename-20261210.md): reproduced Dec 10 (ENOENT, the name stays); not fixed. [K293 unlink() beside an in-flight rename](2026-12/k293-fix-20261210.md): fix on `claude/k293-fix`; VERIFY.

[Four tests red on devel](2026-12/devel-red-tests-20261208.md): frame limit, readindex control, K122 retained, k129; merged in wave 333. [Second set](2026-12/devel-red-tests-2-20261208.md) (K152, two unmount-busy stop tests): tests and fixture only, merged in wave 336. [Test stores under EFS_STORE_ROOT](2026-12/harness-store-root-20261208.md): VERIFY on `claude/harness-store-root`; set the variable before daemon tests. [Six follow-ups](2026-12/store-root-followups-20261208.md): VERIFY on `claude/store-root-followups` (K54 seal wait, killed-test cleanup, qualify.py and test-hosts.md rules). [K239 pthread_detach() crash](2026-12/k239-fence-detach-20261211.md): glibc 2.39 race, fix on `claude/k239-fence-detach`; VERIFY. [K328 failed record write](k/K328.md), Dec 11: a recovery drop or mark waits until the forgotten barrier history is on disk; VERIFY on `claude/adoring-dirac-c4e8c3`. [K330 rebuilt fragment lost again](k/K330.md), Dec 11: the recovery watch pass marks it again instead of forgetting it; VERIFY on `claude/k328-followups`.

| Effort | Checkpoint and owed gates | Authoritative home |
| --- | --- | --- |
| AMD mtime / durable close | Not currently reproducible; investigation parked at user request. Latest control and traced WSL2 cycles passed both lanes with libfuse 3.18.3 and the original 15s limit. Reopen on recurrence; historical failures retained. Earlier AMD reproduction: `scripts/evidence/amd-mtime-close-20261203/run.py` and `scripts/evidence/amd-mtime-close-20261203/close.bt`. C7 remains FAIL independently for strict pwrite. | [Latest trace and disposition](mtime-raft-durability-wsl2-20261206.md), [earlier AMD evidence](../../results/amd-mtime-close-20261203.txt) |
| Test efficiency round 2 | Scoped qualification PASS on combined wave 190; task scratch pruned: 990 native commands, 113 ASan/UBSan/LSan, 100 TSan, 8 live modes and 4 hardware RDMA cases plus identity. Coverage and limits preserved; timings, original failures and release-wide open gates remain source-bound. | [Current qualification](../testing/test-efficiency-round2-20261130.md), [previous qualification](../testing/test-gates-20261130.md) |
| Status structure W171 | N1 restores phase 1a bounds; other phases and mixed reader trials remain in progress. | [Structure plan](2026-11/structure-plan-20261102.md) |
| K174 renamed-file attributes | VERIFY, blocks alpha yes; wave 130 gate `31cc06b36`; candidate run still owed. Original `acc5047f0` unmerged report is historical. | [K174 disposition](k/K174.md) |
| Alpha Stage 1 acceptance | OPEN; K12 injected lost-reply replay passes across leader transfer; historical cause and broader scenarios remain open. Required C7 low-cache POSIX remains open after all four private WSL2 profiles failed. See [candidate evidence](../../results/held-descriptor-wsl2-20261205.md). The [bounded mtime comparison](../../results/mtime-comparison-wsl2-20261205.md) reproduced a 15-second control timeout. The [integrated libfuse 3.18.3 comparison](../../results/mtime-integrated-libfuse318-wsl2-20261206.md) captured a traced timeout. | [Alpha checklist and K register](alpha-1.0-2plus1-checklist.md), [K12 integration gates](../testing/k12-merge-20261202.md), [C7 reproduction](../how-it-works/testing.md#alpha-10-low-cache-posix-gate) |
| Windows and Mac VM 24-hour issue collection | User-directed append integration; timeout and directory/persistence FAILs remain OPEN. Fresh normal runs preparing; collect issues only. Earlier launcher scoped PASS remains source-bound. | [Integration and retained evidence](2026-12/windows-mtime-integration-20261202.md), [launcher qualification](../../results/soak/launcher-root-followup-20261127.md) |
| Stage 3 G/H | Scoped integration/capture PASS on recorded source; P1, A/B and affected acceptance gates remain open. | [Integration qualification](2026-11/stage3-gh-devel-integration-20261127.md) |
| Prepared append admission | Scoped qualification PASS on `65615f71e`; retained failures and host limits qualify the result. Broader acceptance not implied. | [Append qualification](2026-11/append-linux-qualification-20261127.md) |
| T1/T4 transport and rehearsal | Scoped merge gates complete on `5c8975062`; candidate cells, hardware, endurance/memory and unrelated defects remain owed. | [Final qualification](2026-11/t1-t4-final-qualification-20261128.md) |
| W123 crash recovery | Not accepted; dated runtime/performance evidence is not a current process inventory. Standalone ports do not accept the feature. | [W123 state](w123-current.md) |

Completed scoped work remains routed through the [work queue](work-queue.md),
including [W173 qualification and cleanup](../evidence/2026-11-29-efficiency-fixes4.md)
[Windows permission, guard and REPORT corrections](2026-11/windows-final-corrections-20261130.md)
and the historical [K170 refusal qualification](2026-11/k170-linux-qualification-20261125.md).
Their source-specific failures and remaining broader gates remain in those records;
the Windows report retains historical gaps and K217 OPEN.

## Maintaining this index

Keep this page under 120 lines and the Current table at most ten efforts
([W171 phase 1a](2026-11/structure-plan-20261102.md)). The documentation gate
checks both bounds. Update a route when its owner changes; keep the verdict
and exact source in one authoritative home.

Dated pages live under `YYYY-MM/`; undated living documents stay here, including
the [Stage 1 matrix](stage1-acceptance-matrix-20261030.md). File new dated pages
with `scripts/status_layout.py`. Put wave/task entries in the month's
[ledger](2026-11/ledger.md), following its [entry format](2026-11/ledger/README.md);
regenerate the index rather than adding narratives here.

Follow [the evidence rule](../../AGENTS.md#evidence-and-reproducibility) for
source/build, environment, reproduction, PASS/FAIL/NOTRUN and remaining gates.
Raw captures stay outside Git. Archive only superseded records, preserve
source-specific failures and update incoming routes; archiving closes no gate.
Add findings under an unused identity in the [queue](work-queue.md), checking
[work-item details](../backlog/work-items.md) and decisions for collisions.
Keep supporting pages discoverable in the catalog. Accepted design does not
establish completed implementation.

[Qualified guard/stop integration candidate on frozen9305](2026-12/qualified-guard-stop-integration-20261201.md) ports only the two reviewed corrections and tests. Local model/compile checks and original local stop-start failure are explicit; source-bound Linux evidence is carried separately. No mtime repair/runtime/merge PASS.
