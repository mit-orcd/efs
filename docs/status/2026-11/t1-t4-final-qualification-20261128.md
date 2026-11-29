# T1/T4 final qualification and codex branch review — 2026-11-28

**Scoped merge gates complete.** Runtime candidate
`5c89750620aaa7f03485f772bcbd67fb9804c62e` (tree
`2bd3a9e0d79939671bd02ee51f761d54bd35e82d`) includes devel wave 154
`fea6134daa0250325d35657f1eef8294163c1d79`, T1's transport/startup repair,
T4's trimmed evidence, and reviewed historical four-timeout evidence.
No whole candidate, alpha, hardware-performance, memory or endurance verdict
follows. K178 and K197 move to VERIFY, with explicit candidate-plan rows.

In POSIX terms, the repaired background mount opens transport devices and
bootstraps connections in the serving process after fork/setsid. The qualification
soak receives the cell's RDMA transport/device/address instead of silently
running TCP. No write, durability or timeout policy was changed by T1.
T4 contributes investigation evidence and helpers; its rejected port allocator
is absent. Its historical OR results do not qualify the current candidate.

## Final tested results

All results below test exact 5c, not its later documentation commits.

| Gate | Host | Result | Recorded elapsed |
| --- | --- | --- | --- |
| Full default test-all, four jobs | node9900, GCC 11.5/Python 3.9 | 923 completed, FAIL 0, no OVERBUDGET, STATUS COMPLETE; one explicit hardware-RDMA host limitation | 1799s summary, 1810.532s wrapper |
| Full default test-all, four jobs | fstor007, GCC 11.5/Python 3.9 | 923 completed, FAIL 0, no OVERBUDGET, STATUS COMPLETE; same hardware-RDMA host limitation | 1782s summary |
| Full default TSan list | fcstor003, GCC 11.5/Python 3.9 | 83/83 PASS, zero failed | 938s summary, 966.781s wrapper |
| Full default ASan list | fcstor003 | 96/96 PASS, zero failed | 602s summary, 718.677s wrapper |
| Native identity, soak, end identity | amd, GCC 15.2/Python 3.14, rxe0 | 3 PASS/0 FAIL/0 NOTRUN; nine events, 512 current files verified | 900s declared load, 1089.494s child, 1092.985s qualify |
| Recipe, candidate, qualification driver, generated settings, docs | Both full-suite hosts | PASS, each command exit 0 | Per-command receipts retained |

The one full-suite NOTRUN is `tests/test_qualify_rdma_live.py`'s explicit
hardware-RDMA lane limitation. Its hardware-free assertions pass; this is not
hardware RDMA execution. Native rxe0 functional evidence is separately recorded.
RSS remains NOTRUN in the short native rehearsal. No test budget, assertion,
selector list or sanitizer suppression was weakened.

Node9900's pre-existing FUSE client and four idle tiny-files shell sessions were
preserved. This was audited coexistence, not an exclusive-host claim: exact
PID/start-time/executable/mount identity and lack of writer children/listener
conflicts were checked, and a 15-second monitor recorded concurrent processes.
No foreign workload appeared during the accepted gates. Fstor007 admission
waited through external K176/K201 campaigns; refused preflights are retained.
Both hosts used matching task-local FUSE 3.16.2. Cluster-script and Valgrind-header
prerequisites were supplied privately without system installation or API fallback.

## Reproduction and identity

Use an independently reserved compatible Linux host and fresh task-owned roots.
Check out the full tested commit above, record the clean tree, compiler/Python,
FUSE library SHA256, mounts, processes and ports before execution. Full-suite
fixtures use the unchanged repository tests and their own declared quotas/bounds;
no quota, fixture-size or wall-limit overrides were supplied. Use the repository's
normal buffered/direct-I/O choices per test. Preserve every command's argv,
exit, elapsed time, source identity and binary hashes. The accepted commands are:

```sh
make -j16 all
make -j16 efsd
EFS_TEST_JOBS=4 bash scripts/make_test_summary.sh
python3 tests/test_make_test_recipe.py
python3 tests/test_candidate_run.py
python3 tests/test_qualify_driver.py
python3 scripts/gen_settings.py --check
make docs-check
bash tests/sanitizer_check.sh tsan
bash tests/sanitizer_check.sh asan
```

Run sanitizer modes sequentially on a free host, using their full source-derived
lists and default bounds. Build parallelism was 16; full-suite parallelism was
four. Set `EFS_FUSE_PREFIX`/library search paths to a compatible private FUSE
3.16.2 prefix. For cluster-stop fixtures, `EFS_CLUSTER_SCRIPTS` pointed to a
private copy of six clean files from cluster commit
`301e21671afec9025e8a1f08735e49bf6cac2a0c`: `cluster.sh`, `ct-up.sh`, `gw-up.sh`,
`lib/client-stop.sh`, `lib/client-user.sh`, `lib/transfer.sh`. The test substitutes
fake transports and does not operate a real cluster. Provide matching Valgrind
3.26.0 runtime/headers using task-local PATH, CPATH and VALGRIND_LIB where needed.
The signed header RPM SHA256 was
`8cc93644059ede3564bce2d1530e66d76ae6d631baa7bdeb6af55a4c8cfa919e`;
node9900's private runtime RPM SHA256 was
`30cfbc6af974f8d2c816184fad6445595912065aaab382d7c10ca4c6a51442cb`.
Exact extracted dependency hashes and paths are in the external receipts.

The complete native command, topology, quotas, ports, workload and cleanup
method are in [T1's source-bound evidence](k178-soak-cell-transport-20261128.md).
Its normal daemonized parent uses three members/two mounts; the separate
rehearsal grows from five to seven members with two workload mounts. All 4603
tracked archive entries and four product/fault binary hashes were checked before
and after the run. All 13 member and five client starts, plus ten parent starts,
reconcile to RDMA startup logs.

After capture, transfer and hash-verify text evidence, confirm no task-owned
mount or executable/cwd/fd references remain, then delete only the identified
scratch/build/store roots and release their locks. Keep original failures,
source/binary identities, manifests and PRUNED/cleanup receipts. Protected and
unrelated processes are never part of that cleanup.

## Retained evidence and independent review

External root: `/Users/mike/efs-artifacts/t1t4-combined-gates-20261128/`.

| Evidence | Manifest SHA256 | Parent review |
| --- | --- | --- |
| `5c-node0-full/t1t4-5c-gates-20261128-node9900-attempt1/` | `4c1db380f2e17cc060faeb33f915ba100c195866780174f35f917471c9a6f67e` | Raw 923 unique timing rows, all rc 0/within budget; all eight commands rc 0; active monitor max gap 15.094s, no foreign workload |
| `5c-node0-full/t1t4-5c-readiness-20261128-node9900/` | `00a559793f33a6c691cb59dbd111b44b46781bc1927d4d4b5eefaa3151a11275` | 12 readiness commands, unchanged limits |
| `5c-full-sanitizers/t1t4-5c-sanitizers-20261128-fcstor003-attempt1/` | `c9c0cfb06371180397cdd1fbbe2b0697fde3ff3557c0fe8dd6d46ae8beb8cc1f` | All 208 files hashed; raw exact 83/96 selector lists PASS; 113 monitor snapshots, no foreign workload |
| `/Users/mike/efs-artifacts/agent-T1-20261128-5c897506/` | `92915e77dca6e8a9acb19ec6da22d9e889a80f422cb1d7becc72c9721c6122d9` | All 125 files hashed; raw gate counts, matching initial/final source keys and binary hashes, nine events and 512 files checked |

Second-host independent review verified all 76 unique files (including the nested
seven-file refused preflight), all 923 timing rows, all eight successful commands
and the explicit sole hardware limitation. Active monitor maximum gap was
15.011 seconds, final coverage gap 1.223 seconds, with no foreign workload.
The larger 75.351-second handoff gap occurred between readiness and the full run,
not during any accepted command.

- `5c-fstor-full/t1t4-5c-gates-20261128-fstor007-attempt1/SHA256SUMS`:
  `0d49bb9914ed70c3b62b4d98e89e4140e6d0b581be123a055c0d64e397be05e7`.
- Its readiness manifest:
  `968ed67143187a009e1c98a5e92b19ccc6b153011385b3b375ebf2728646c016`.
- Preserved initial refused preflight manifest:
  `4f62773b3d13fa1354fe35e3ae69f412a34b454e6e6400c1357f001e38708c8e`.

Cleanup is separately receipt-bound; sealed text evidence is retained when owned
build/store roots are pruned. No cleanup changes the gate verdicts.

## Original failures and superseded attempts

These results remain immutable and do not become PASS through later reruns:

- Original daemonized rxe0 startup failures versus passing foreground controls;
  corrected exact-78 controls and later identity/soak reruns are separate.
- The first soak-only invocation passed its soak but was overall NOTRUN because
  initial identity was unselected. Later `identity,soak` runs close that missing
  gate only on their recorded sources.
- Original stock amd TSan runtime SIGILL, controlled private-runtime correction,
  and the corrected-runtime full TSan list's K96 kernel-OOM failure on the small
  VM remain documented. Higher-capacity complete lists are separate evidence.
- d66 fstor007 attempts were interrupted for external-workload avoidance and
  source refresh. Attempt two's 150-command checkpoint became 151 completed
  before shutdown, with no final per-command table: INCOMPLETE, not full PASS.
- be1 full suites on fcstor003/004 completed 916 commands with zero command
  failures but four NOTRUN markers and five budget overruns each. Missing cluster
  scripts/headers, the misleading successful-test NOTRUN text and the explicit
  hardware lane are distinguished. Corrected prerequisites and success wording
  do not rewrite those original INCOMPLETE results.
- Quiet slow-host D39 controls exceeded unchanged limits with CPU time near wall
  time; faster-host model controls passed. The 092 fstor full run still had a
  genuine K96 10.458s/10s overrun in its eight-job pool. Three later K96 diagnostic
  runs overlapped an external campaign and are not quiet-host evidence.
- Exact-567 fstor full 919 and its 83/96 sanitizer/native results passed, then
  devel wave 154 changed runtime/protocol. An unintended second-host 567 launch
  after a source-guard mismatch reached some pooled tests before owned cleanup;
  it is INCOMPLETE. The launcher was repaired and locally tested to execute no
  action on a Git-read failure or source mismatch before subsequent launches.
- T4's historical OR attempt is a software-RDMA rehearsal on patched runtime
  `24494f47a`, not the landing source: 80 attempted, 70 zero exits, ten nonzero;
  not all zero exits establish full RDMA proof. K41 19/20, failed mounts and late
  rxe initialization refusals remain distinct. The removed port patch and both
  retained patch artifacts are identified in [T4's report](t4-or-rerun-20261128.md).

## Codex branch disposition and remaining gates

Six old codex branches were independently reviewed. Merge-soak's sole document
is byte-identical to its landed version. Mac-soak's shared repairs and cgroup
integration are landed or superseded; attributes is an exact alias of flock.
No old aggregate source tree was merged wholesale. Original dirty work remains
preserved, including 22 flock experiment files with verified restore receipts.
Natural distributed-soak attribution and unqualified full-client capture remain
OPEN/NOTRUN; archival review does not resolve them.

Useful missing work retained here is the historical four-timeout baseline and
its guarded reproducer ([scope and original failures](../../../results/soak/four-timeout-control-20261122.md)),
and the ENOMEM diagnostic generator's queued-lock/API repairs. The latter's
original compile failures are retained; corrected 28-case tests plus concurrent
terminal/loss-negative controls pass. Its wave-154 stand-ins model no full member
and do not qualify K176's full-store state machine. These helper-only changes and
later status/graph commits leave product code, default test code and sanitizer
selector lists unchanged; final Git diff checks establish that correspondence.
Candidate-plan and status inputs changed after 5c and are separately revalidated
locally on the final tree; the 5c full runs did not test the new plan rows.
`make docs-check` and all 54 candidate-driver regressions pass locally. The first
sandboxed driver attempt had 32 errors because `ps` was denied; the authorized
rerun passed in 19.175s. A manually edited ledger index initially failed its
generator check; a proper ledger entry and regenerated index corrected it.

Still owed: full candidate Q3R/Q6R/Q9R cells, SR/endurance and applicable memory
obligations, actual hardware RDMA qualification, and unrelated open defects such
as K201. K197's early-failure “within 30s” wording and separately observed late
rxe initialization refusals are not fixed by the startup relocation. No alpha
promotion or whole-row T4 acceptance is claimed.
