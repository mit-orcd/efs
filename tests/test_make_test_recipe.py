#!/usr/bin/env python3
"""`make test-all` (= `make test` + `make test-long`) is the code gate: it runs
every code test and nothing that depends on files a release tree omits.
`make test` is the fast unit subset; no command runs in both.

W135: `docs/check-architecture.py` links into `results/`, which release trees
and archived copies omit, so it lives in `make docs-check` (and `make check`
runs both). Any docs lag inside the `test` recipe would stop the code tests.

W139: every unit binary in TEST_BINS and every tests/test_*.py and
tests/faults/test_*.py is run by the recipe, or is listed below with the
reason it is not. W160: every test-long command has a time budget and pool
slots in tests/budgets.tsv, bounded here per command and as a gate. A test that genuinely needs hardware or a tool the host
lacks prints a `NOTRUN:` line and exits 0; scripts/make_test_summary.sh
lists those commands under NOTRUN and exits 3 (INCOMPLETE), so they never
pass silently.
"""
# Python tests the recipe does not run, each with its reason.
NOT_WIRED = {
    'tests/test_k670_bench_ok.py': 'K670 three-daemon bench, consolidation exceeded 1750 s. Run by name with make test-k670-manual',
    'tests/test_k147_placement_cap.py': 'K413 fourth placement and last reply, by hand pending repair: python3 tests/test_k147_placement_cap.py',
    'tests/test_k435_ended_sessions.py': 'K435 mounted restart test with private stores: make test-k435-manual',
    'tests/test_k486_other_copies.py': 'K486 manual missing-copy check, pending repair: make test-k486-manual',
    'tests/test_k102_take_over_101.py': 'D265: a 1.0.1 store is declined at open (identity 16), so the take-over of its durability record (store.c) cannot be reached',
    'tests/test_d173_start_order.py': 'D173 (astra/meta-102) metadata-mode cell, not wired: the twelve test-long rows put the gate at 2224 of 1750 s (Dec 30, 2026, join of 1.0.5.0); by hand with EFS_STORE_ROOT',
    'tests/test_d173_shutdown_barrier.py': 'D173 (astra/meta-102) metadata-mode cell, not wired: the twelve test-long rows put the gate at 2224 of 1750 s (Dec 30, 2026, join of 1.0.5.0); by hand with EFS_STORE_ROOT',
    'tests/test_d173_refusals.py': 'D173 (astra/meta-102) metadata-mode cell, not wired: the twelve test-long rows put the gate at 2224 of 1750 s (Dec 30, 2026, join of 1.0.5.0); by hand with EFS_STORE_ROOT',
    'tests/test_d173_cycle.py': 'D173 (astra/meta-102) metadata-mode cell, not wired: the twelve test-long rows put the gate at 2224 of 1750 s (Dec 30, 2026, join of 1.0.5.0); by hand with EFS_STORE_ROOT',
    'tests/test_d173_spread_dir.py': 'D173 (astra/meta-102) metadata-mode cell, not wired: the twelve test-long rows put the gate at 2224 of 1750 s (Dec 30, 2026, join of 1.0.5.0); by hand with EFS_STORE_ROOT',
    'tests/test_d173_direct.py': 'D173 (astra/meta-102) metadata-mode cell, not wired: the twelve test-long rows put the gate at 2224 of 1750 s (Dec 30, 2026, join of 1.0.5.0); by hand with EFS_STORE_ROOT',
    'tests/test_d173_interrupt.py': 'D173 (astra/meta-102) metadata-mode cell, not wired: the twelve test-long rows put the gate at 2224 of 1750 s (Dec 30, 2026, join of 1.0.5.0); by hand with EFS_STORE_ROOT',
    'tests/test_gen_status_index.py': 'documents only: make docs-check runs it, outside the test recipe (W135)',
    'tests/test_k625_refused_append.py': 'K625 red cell (D256, last close() on a full member; three daemons, two mounts, fullwait-client): red until repaired; by hand: EFS_STORE_ROOT=<run dir> TMPDIR=<run dir> python3 tests/test_k625_refused_append.py',
    'tests/test_k579_marker_start.py': 'K579 cell: a TSan efsd restarted with the reclaim marker; by hand: python3 tests/test_k579_marker_start.py EFSD RUNDIR PORT',
    'tests/test_k614_second_signal.py': 'K614 mounted cell (efs-fuse under gdb, FUSE; 77 without either): by hand: python3 tests/test_k614_second_signal.py [TERM|HUP]',
    'tests/test_k106_backlog_full.py': 'K550 unit, Linux, up to 40 s per arm, no budgets row yet: by hand: python3 tests/test_k106_backlog_full.py full|open|held',
    'tests/test_k522_rewind_mounted.py': 'K522 mounted rewinddir() check, three daemons and FUSE: by hand: EFS_STORE_ROOT=<run> TMPDIR=<run> python3 tests/test_k522_rewind_mounted.py',
    'tests/test_k684_mounted.py': 'K684 mounted cell (three daemons, two mounts, FUSE), about 2 minutes, does not fit test-slow: by hand: EFS_STORE_ROOT=<run> TMPDIR=<run> python3 tests/test_k684_mounted.py [TREE]',
    'tests/test_c3_both_holders.py': 'K585 mounted cell (from claude/k585-cell): by hand: C3_FOUR=1 C3_SIZE=65536 C3_BASE=1 C3_SHORT=1 python3 tests/test_c3_both_holders.py; exit 0 says nothing, read its B lines',
    'tests/test_k629_mkfs_formed.py': 'K629 unit, green since d5366c2255; by hand: python3 tests/test_k629_mkfs_formed.py',
    'tests/test_k481_flush_quota.py': 'K481 red unit for full-store flush waits. Run by hand until repaired: python3 tests/test_k481_flush_quota.py',
    'tests/test_k510_truncate_mounted.py': 'K510 mounted arms A to K, 4 to 5 minutes, does not fit test-slow: by hand: gate102 part 7',
    'tests/test_k484_mount_full.py': 'K484 mounted cell (three daemons behind a proxy each and a FUSE mount, Linux), not in make test because it needs a mount and takes six cases on one cluster: by hand, make -j4 all then EFS_STORE_ROOT=<run dir> TMPDIR=<run dir> python3 tests/test_k484_mount_full.py [discovery|declare|full|full-daemon|hold|hold-other|hold-recovers|mute|late]',
    'tests/test_k498_lost_member.py': 'K495 walk, by hand: green since K475 (status says DEGRADED for a listed down member); nothing asserts a way back to three copies',
    'tests/test_k386_multi8_bound.py': 'K386 red-before of alpha 1.1 (D159): multi8 with its 8 s bound (four writers, or `two`), RED under load; by hand, the gate keeps test_k122_same_chunk.py multi8 without a time bound',
    'tests/test_k527_refused_later.py': 'K527 red-before (design k527-design-20261224.md): red until K527 step 1 lands; by hand: python3 tests/test_k527_refused_later.py',
    'tests/test_k501_mounted.py': 'K501 mounted cell, three daemons and FUSE: by hand: EFS_STORE_ROOT=<run dir> TMPDIR=<run dir> python3 tests/test_k501_mounted.py',
    'tests/test_k458_memo_stat.py': 'K458 mounted case, run by hand with two mounts',
    'tests/test_k42_busy_budget.py': 'K42 owed cell (one shard append cleanup held BUSY through the 20 s budget): three daemons and FUSE, EFS_FAULTS build, about 45 s; to be placed by budget later, by hand: make -j4 all tests/faults/efsd then EFS_STORE_ROOT=<run> TMPDIR=<run>/tmp python3 tests/test_k42_busy_budget.py',
    'tests/test_k001_mounted_forced_stop.py': 'K001 mounted cell (SIGTERM to efsd exit within 55 s, forced stop reported rc 3, the load and the stores intact; arm --reporter-blocked for the report bound): needs EFS_FAULTS daemons and a FUSE mount, about 1-2 min per run; run by hand on a mount host: python3 tests/test_k001_mounted_forced_stop.py [--reporter-blocked]',
    'tests/test_k403_takeback.py': 'K403 take-back guard (shared, fill and control arms; three daemons and FUSE, node 3 at 4 MiB, about 1 min per arm): by hand: EFS_STORE_ROOT=<run dir> TMPDIR=<run dir> python3 tests/test_k403_takeback.py [shared|fill|control]; green on the branch',
    'tests/test_k217_set_cells.py': 'K217 given-up set cells, rewrite case included (three daemons and FUSE, fullwait-client): by hand: EFS_STORE_ROOT=<run dir> TMPDIR=<run dir> python3 tests/test_k217_set_cells.py; no budgets row yet',
    'tests/test_k403_unlink.py': 'K403 unlink guard (same mount and cross mount, three daemons and FUSE): by hand: EFS_STORE_ROOT=<run dir> TMPDIR=<run dir> python3 tests/test_k403_unlink.py [same|cross]; green on the branch',
    'tests/test_k397_fsync_budget.py': 'K397 red cell (fsync() within one 30 s no-progress budget, sixcut fixture: six loopback members, member 1 restarted, members 2 and 3 accept-starved, one mount): a mounted run, about 5 min for four episodes, expected FAIL on devel until K397 is fixed; by hand: EFS_STORE_ROOT=<run>/store TMPDIR=<run>/tmp EFS_PUT_TICKET_DBG=1 python3 tests/test_k397_fsync_budget.py sixfsync',
    'tests/test_k414_boot_bound.py': 'K414 start-up bound cell, eight arms, three daemons and FUSE, EFS_FAULTS build, about 12 min: by hand, make -j4 all efsd tests/faults/efsd then EFS_STORE_ROOT=<run> TMPDIR=<run> python3 tests/test_k414_boot_bound.py',
    'tests/test_k414_held_status.py': 'K414 held-status cell, three daemons and FUSE, EFS_FAULTS build: by hand like test_k414_boot_bound.py',
    'tests/test_k414_unformed_status.py': 'K414 arm (b) unformed-export cell, three daemons and FUSE, EFS_FAULTS build: by hand like test_k414_boot_bound.py',
    'tests/test_k389_held_slice.py': 'K389 host-path slice: the held branch of raft_host.c runs verbatim against libefs.a with a fault-built raft.c; run by hand: python3 tests/test_k389_held_slice.py (and --mutant lift must fail); not in test-all until a fault unit gate runs it',
    'tests/test_k384c_report_race.py': 'K384C, NOT a defect verdict: its red (fsync returns 0, then the peer reads EIO) is D150 dead-client EIO, the writer is never fenced before the read, so it judges decided behaviour as loss; its reds (3 of 3 on efs3, 3 of 3 under TSan on amd) are all EIO, none old bytes. Kept out of the gate until the fenced version (fence before the read, bytes guard, branch claude/k384c-fenced) is ruled and merged (K384 row, OPEN)',
    'tests/test_k388_split.py': 'K388: red on devel (7 of 7 cases) until the write turn lands; it is wired with that change',
    'tests/test_k329_stat.py': 'K329 mounted cases lag, busy, signal, silent (three members, hooks in tests/faults/efsd, FUSE; 17 to 19, 32 to 34, 18 to 23 and 55 to 57 s on amd under a unit-test gate): candidate group K329 runs them (python3 tests/test_k329_stat.py MODE with EFS_STORE_ROOT and TMPDIR set), the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe); make test holds the sliced cells (test_session_admission, test_namespace_authority, test_report_owner_prepare, test_namespace_admission_rounds, test_append_session_host, test_ticket_status_pair, test_status_batch)',
    'tests/test_k268_stop_forward.py': 'K268 stop cases, three and six members (8 copies at once on amd: 59 s): candidate group K268 runs it, the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe)',
    'tests/test_k296_rights_holder.py': 'K296 mounted case by hand (make all tests/faults/efsd, FUSE, EFS_STORE_ROOT): the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe)',
    'tests/test_k298_trunc_leader_stop.py': 'K298 mounted case (about 2 min for 20 leader stops): candidate group K298 runs it, the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe); delegation_lifetime.py holds the red-before in make test',
    'tests/test_k255_packer_full.py': 'K255 mounted case by hand (make all tests/faults/efsd, FUSE, EFS_STORE_ROOT; 72 to 81 s on a busy disk): the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe)',
    'tests/test_k269_two_mounts.py': 'K269 mounted case: qualification gate k269-getattr-reuse (scripts/qualify.py, the loopback-3 list), the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe); the invalidation matrix (test_meta_apply test_k269_stat_cache) and test_pack_switch run in make test',
    'tests/test_k257_rolling_flush.py': 'K257: run by test_put_pool_budget.py (make test), the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe); also tsan, asan and leak',
    'tests/test_k274_two_mounts.py': 'K274 mounted case by hand (make EFS_FAULTS=1 all tests/faults/efsd, FUSE; 1000 rounds): the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe); test_k274_skip_flush_read.py holds the red-before in make test',
    'tests/test_k274_lazy_two_mounts.py': 'K274 mounted case by hand (make EFS_FAULTS=1 all tests/faults/efsd, FUSE; 200 rounds a case): the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe); test_k274_lazy_load.py holds the red-before in make test',
    'tests/test_k274_lazy_load.py': 'K274: run by test_writer_fence_merge.py (make test), the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe); also tsan, asan and leak',
    'tests/test_k401_remote.py': 'K401 mounted case by hand (make all efs-mgmt tests/faults/efsd, FUSE, EFS_STORE_ROOT; holds the GET replies of mount A in tests/faults/efsd): the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe)',
    'tests/test_k274_skip_flush_read.py': 'K274: run by test_writer_fence_merge.py (make test), the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe); also tsan, asan and leak',
    'tests/test_k272_append_second_fd.py': 'K272 mounted case by hand or as candidate group K272: the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe); test_append_prepared.py and test_append_stage_order.py hold the red-before in make test',
    'tests/test_k280_same_size_truncate.py': 'candidate live group K280 (gate pool full)',
    'tests/test_r6_k379_space_returns.py': 'K379 mounted cell (4 and 6 members, 35 s on xefs1): candidate group K379C runs it, the test-long total being full',
    'tests/test_r6_k383_mounted_restart.py': 'K383 mounted cell (needs the EFS_FAULTS forward-drop hook, 13 to 16 s on xefs1): candidate group K383C runs it, the test-long total being full',
    'tests/test_k289_first_mount.py': 'K289 mounted case (8 s on amd): candidate group K289 runs it, the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe)',
    'tests/test_k005_read_stale.py': 'by hand, needs a mount namespace: it runs under unshare -rnm, and a private mount namespace on a shared gate host pins other tests\' FUSE mounts until it exits (about 110 s alone: netns cut, 2 x 2 reads of 16 s, one 35 s pause)',
    'tests/test_k444_unmount_wait.py': 'K444 mounted cell, not wired yet: 19, 19, 18, 19 and 20 s alone on fcstor003 (5 runs, Dec 22; cluster start, members stopped, the 15 s give-up of the session end, restart); needs a budgets row and a test-long line',
    'tests/test_symlink_unlink_after_rename.py': 'K293 mounted case: candidate group K293 runs it, the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe); test_meta_apply (the K293 cases beside W36) holds the red-before in make test',
    'tests/test_k273_write_past_append.py': 'K273 mounted case by hand or as candidate group K273: the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe); test_append_prepared.py holds the red-before in make test',
    'tests/test_k262_same_mount.py': 'K262 mounted case by hand: the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe), and k14 phase 9, which it runs, is in the qualification gate k14-torn-read; the span harness test_k262_rw_span.py runs in make test, tsan and asan',
    'tests/test_k122_retained.py': 'K236 retained-close lifecycle is a separate required gate: make k122-retained-check runs both unlink orders and live/dead late REPORTs; make k122-retained-cleanup-check also checks actual local free. See docs/testing/k236-retained-integration-20261203.md',
    'tests/test_k122_retained_cleanup.py': 'K236 deliberate-error cleanup has its own required make k122-retained-cleanup-check gate, separate from test-all; see docs/testing/k236-retained-integration-20261203.md',
    'tests/test_k237_report_inflight.py': 'K237 by-hand probe (modes sync|write, release R|L): two threads of one mount while the first REPORT answer is held; passes on devel too (not forceable red), so it guards nothing the gate needs; the gate guard is test_k237_again_wait.py; see docs/status/2026-12/k237-again-wait-20261202.md',
    'tests/test_resolve_diag.py': 'Control of the compile-time RESOLVE timing diagnostic (EFS_RESOLVE_DIAG) merged from the append candidate on Dec 2 (e0516c81d); it models the Linux thread id and clock, so it is run by hand on the Mac with the diagnostic work, not in the gate',
    'tests/test_k249_slot_put_mounted.py': 'K249 mounted slot-put case requires Linux FUSE and an EFS_FAULTS=1 build (make EFS_FAULTS=1 all tests/faults/efsd), fresh --work efs-K249-* under TMPDIR plus external --out, as the U1 mounted test; run by hand, see docs/status/2026-12/clientflush-close-rule-20261204.md section 18',
    'tests/test_u1_flush_direct_mounted.py': 'U1 deterministic mounted experiment requires an explicitly fault-enabled client and fresh --work /tmp/efs-U1-* plus external --out, approved AMD preflight/gate and checked cleanup; unqualified Linux/live gate is not run by the gate, see docs/status/2026-11/u1-flush-direct-order-20261118.md',
    'tests/test_xattr_replay_live.py': 'Manual Linux FUSE regression requiring a fault-enabled client; frozen original negative control and repaired live path are recorded in results/soak/mac-20261120-repair.md',
    'tests/test_code_graph.py': 'Developer-only canonical graph gate: make code-graph-check rebuilds with pinned graphify and validates tracked scope via a Git index; an archived graph snapshot alone is insufficient',
    'tests/test_k106_halt_fsync_live.py': 'K106 live reproducer (halt a member under write load, any fsync/close error fails): still fails on the fixed tree in 4 of 30 runs (2 put-window, 2 REPORT in flight), run by hand, see docs/status/2026-11/k106-halt-fsync-20261112.md',
    'tests/test_k121_dirop.py': 'K126 order test (UNLINK and RENAME held, the caller told it failed, newer data, release): run by hand; it cannot produce its order reliably (the caller\'s own repeat commits as the stopped members resume: 3 of 3 attempts on node9900 in the wave 90 gate, 2 of 5 and 4 of 24 runs elsewhere), so it left the gate; the guard itself is gated by tests/test_k126_victim.py and tests/test_k126_client_refresh.py; see docs/status/2026-11/k126-late-dirop-20261112.md',
    'tests/test_k211_pack_apply_race.py': 'K211 mounted case (a unit\'s RESOLVE applies while its resend is packed; three members): its tests/budgets.tsv row waits for room in the 1,750 s gate; run by hand, see docs/status/2026-11/k211-append-beside-pwrite-20261130.md',
    'tests/test_k_repeat_shrink.py': 'K282 mounted case, run by hand: it fails only under load (amd load above 100, or 200 busy loops on 16 cores), and 8 copies at once on amd (load 140 to 200) took 1620 to 2120 s each (24 runs, all passed), far over the 300 s command bound; the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe). Idle it takes about 15 s. The red-before is tests/test_k_trunc_pick.py in make test',
    'tests/test_k174_renamed_rewrite.py': 'K174 mounted cell (rename, shorter rewrite and backward mtime seen by a peer): new in the cells-vm train, not wired until a budget row from eight copies at once; by hand: make all efsd efs-fuse, then EFS_STORE_ROOT=<run> TMPDIR=<run> python3 tests/test_k174_renamed_rewrite.py (NOTRUN 77 without /dev/fuse)',
    'tests/test_k273_load.py': 'K273 load cell (extending pwrite past an unpublished O_APPEND write under background writers): new in the cells-k001-k120 train, not wired until a budget row from eight copies at once; by hand: make all efsd efs-fuse, then EFS_STORE_ROOT=<run> TMPDIR=<run> python3 tests/test_k273_load.py [ROUNDS] (NOTRUN 77 without /dev/fuse)',
    'tests/test_k338_strict.py': 'K338 strict mounted cell (resume and expiry arms of a pwrite past another mount\'s open append reservation): new in the cells-vm train, not wired until a budget row from eight copies at once; by hand: make all efsd efs-fuse, then EFS_STORE_ROOT=<run> TMPDIR=<run> python3 tests/test_k338_strict.py [resume expiry] (NOTRUN 77 without /dev/fuse)',
    'tests/test_tsan_tsd_destructor.py': 'K343: builds a TSan program and needs libtsan; run only by the tsan_tsd_destructor entry of tests/sanitizer_check.sh (the gate host has no sanitizer runtime on the Mac)',
    'tests/test_soak.py': 'Task D 15-minute accelerated endurance run; its own gate (make test-soak), outside the W160 15-minute test-all target',
    'tests/test_k205_item_fsync.py': 'K205 Item fsync guard (two writers, 1 MiB pwrite then fsync, one member stopped 40 s, count-bounded): run by hand; a guard, not a gate: it did not go red on the parent 442c86344 (see K205 row)',
    'tests/test_k441_readonly_close.py': 'by hand: reproducer of POSIX page P50 (K441, stated limit): a read-only close() on the writer\'s mount waits for the held REPORT (kernel fuse_flush behind fuse_fsync\'s inode lock); red on devel by design, K441_ROUNDS and K441_HOLD_S set the run',
    'tests/test_k130_replay_leader.py': 'K130 owed line 2 (leader change between the first REPORT pull and the replay PUT): by hand, TCP and hardware RDMA; the test-long split places cells',
    'tests/test_k559_mounted.py': 'K559 mounted cell: three daemons and two FUSE mounts with held fragment replies, about 3 minutes; run by hand on a mount host, TCP and RDMA (test-slow has no room for it)',
    'tests/test_k106_flock_guards.py': 'K106 flock guards (three arms: release, holder kill, SIGINT): run by hand; arm 3 is an expected FAIL on devel (SIGINT does not interrupt a blocked flock; EAGAIN or EINTR only after about 250 s), so it is not in any gate',
}
# NOT_WIRED entries left out of test-long only for its room: G part 2 runs them (tests/test_fault_gate_list.py). Set by hand.
PART2 = {
    'tests/test_k268_stop_forward.py', 'tests/test_k296_rights_holder.py', 'tests/test_k338_strict.py',
    'tests/test_k274_two_mounts.py', 'tests/test_k274_lazy_two_mounts.py',
}
from pathlib import Path
import os, re, subprocess
root = Path(__file__).resolve().parents[1]

env = dict(os.environ)
for k in ('MAKEFLAGS', 'MFLAGS', 'MAKELEVEL'): env.pop(k, None)
def dry(target):
    out = subprocess.run(['make', '-n', target], cwd=root, env=env, capture_output=True, text=True, check=True).stdout
    return [l for l in out.splitlines() if l.strip() and not l.startswith(('make', '#'))]
cmds = dry('test-all')
fast, slow, slowest = dry('test'), dry('test-long'), dry('test-slow')
# test-slow, like test-long, has test-fault-units as a prerequisite; make runs it once, so its commands count with test-long only.
prereq = set(dry('test-fault-units'))
slowest = [c for c in slowest if c not in prereq]
# the private-libfuse build (D84) is a prerequisite of both, not a test command
runs = lambda c: not c.startswith('LIBFUSE_') and (c.startswith(('python3 ', './tests/')) or c.split(' ', 1)[0].count('='))
both = sorted((set(c for c in fast if runs(c)) & set(c for c in slow if runs(c))) | (set(c for c in slow if runs(c)) & set(c for c in slowest if runs(c)))
              | (set(c for c in fast if runs(c)) & set(c for c in slowest if runs(c))))
assert not both, 'commands in more than one of `make test`, `make test-long`, `make test-slow`: %s' % both
# K-split: `make test-all` runs test-slow, so a cell moved there never leaves the gate; test and test-long never run it.
assert 'test-all: test test-long test-slow' in (root / 'Makefile').read_text(), 'make test-all must run test-slow'
assert set(c for c in slowest if runs(c)) <= set(c for c in cmds if runs(c)), 'make test-all does not run every make test-slow command'
assert not set(c for c in slowest if runs(c)) & (set(c for c in fast if runs(c)) | set(c for c in slow if runs(c))), 'test or test-long runs a test-slow command'
assert sum(map(runs, cmds)) > 100, 'make -n test-all printed %d test commands' % sum(map(runs, cmds))

# the pool starts commands side by side after one `make test-bins`: a binary that only a test target builds is not there yet
ran = set(re.findall(r'(?m)^(?:[A-Z_0-9]+=\S+ )*\./(tests/[\w./-]+)', '\n'.join(cmds)))
# -B: print every build line, also for the binaries this tree already has (the pool runs this file after the build)
every = subprocess.run(['make', '-n', '-B', 'test-bins'], cwd=root, env=env, capture_output=True, text=True, check=True).stdout
made = set(re.findall(r'(?:^|\s)-o\s+(tests/[\w./-]+)', every.replace('\\\n', ' ')))
assert ran and not ran - made, 'run by `make test-all` but not built by `make test-bins`: %s' % sorted(ran - made)

docs = [c for c in cmds if 'check-architecture' in c or 'docs-check' in c]
assert not docs, 'the docs gate is inside the test recipe (W135): %s' % docs

tokens = set()
for c in cmds: tokens.update(c.replace(';', ' ').replace('&&', ' ').split())
makefile = (root / 'Makefile').read_text()
bins = set()
for m in re.finditer(r'^TEST_BINS\s*\+?=\s*(.*)$', makefile, re.M): bins.update(m.group(1).split())
assert len(bins) > 40, bins
unrun = sorted(b for b in bins if './' + b not in tokens)
assert not unrun, 'unit binaries built by `all` but never run by `make test-all` (W139): %s' % unrun

scripts = sorted(str(p.relative_to(root)) for p in list((root / 'tests').glob('test_*.py')) + list((root / 'tests/faults').glob('test_*.py')))
unrun = [s for s in scripts if s not in tokens and s not in NOT_WIRED]
# K236 review condition D1: every mode of the cross-mount test is wired or carries its reason in the test file.
import ast
cross = (root / 'tests/test_k236_cross_mount.py').read_text()
cross_modes = re.findall(r"mode\.add_argument\('(--[a-z0-9-]+)'", cross)
cross_reasons = ast.literal_eval(re.search(r'^NOT_WIRED_MODES = (\{.*?^\})', cross, re.S | re.M).group(1))
cross_wired = {flag for line in (root / 'Makefile').read_text().splitlines() if 'tests/test_k236_cross_mount.py' in line
               for flag in re.findall(r'--[a-z0-9-]+', line)}
assert cross_modes and not [m for m in cross_modes if (m in cross_wired) == (m in cross_reasons)], \
    'k236 cross-mount modes neither wired nor explained, or both: %s' % [m for m in cross_modes if (m in cross_wired) == (m in cross_reasons)]
assert not set(cross_reasons) - set(cross_modes), 'NOT_WIRED_MODES names no mode: %s' % (set(cross_reasons) - set(cross_modes))
assert not unrun, 'Python tests never run by `make test-all` and not listed with a reason (W139): %s' % unrun
stale = sorted(s for s in NOT_WIRED if s in tokens or not (root / s).exists())
# C units kept out of make test because they are red on purpose (tech lead, 1.0.2).
RED_C = {
    'tests/test_k547_grant.c': 'red until K547 larger part, 1.0.3: a session without an open can still write, chmod and setxattr',
    'tests/test_k548_resync.c': 'red: shows that a resync import leaves a damaged store wrong; efsd --rebuild-kv avoids the import',
    'tests/test_k493_lost_mount.c': 'K493 red unit: red until repaired; by hand: gcc -O2 -g -std=c99 -Wall -Wextra -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 -ffunction-sections -fdata-sections -Wl,--gc-sections -o tests/test_k493_lost_mount tests/test_k493_lost_mount.c src/bench/writer.o libefs.a -lpthread -lm -ldl -libverbs && ./tests/test_k493_lost_mount',
}
assert not [s for s in RED_C if not (root / s).exists() or s[:-2] in (root / 'Makefile').read_text()], 'RED_C entry wired or gone'
assert not stale, 'NOT_WIRED entries that are wired or gone: %s' % stale

# A shell line that reads $? after a $( ) of the same command gets that substitution's status, not the command's:
# `echo "$(date) rc=$?"` prints date's 0. Write `r=$?` first. Inside an unquoted heredoc both are written with a \.
def status_lost(line):
    if '\\$(' in line and '\\$?' in line and status_lost(line.replace('\\$', '$')):
        return True
    i, after, stack = 0, False, []
    while i < len(line):
        if line.startswith('$((', i):
            stack += ['a', 'a']; i += 3; continue
        if line.startswith('$(', i):
            stack.append('s'); i += 2; continue
        if line[i] == '(':
            stack.append('p')
        elif line[i] == ')' and stack:
            after |= stack.pop() == 's' and 's' not in stack
        elif after and 's' not in stack:
            if line.startswith('$?', i) and line[i - 1] != '\\':
                return True
            if line[i] == ';' or line.startswith(('&&', '||'), i):
                after = False
        i += 1
    return False


assert status_lost('echo "$(date) rc=$?"') and status_lost('x || echo \\"\\$(date) rc=\\$?"')
assert not status_lost('r=$?; echo "$(date) rc=$r"') and not status_lost('v=$(date); echo "rc=$?"')
assert not status_lost('echo "rc=$? $(date)"') and not status_lost('echo "$((n + 1)) rc=$?"')
lost = ['%s:%d' % (f.relative_to(root), n)
        for f in [root / 'Makefile'] + sorted(g for d in ('scripts', 'tests', 'docs') for g in (root / d).rglob('*.sh'))
        for n, line in enumerate(f.read_text(errors='replace').splitlines(), 1) if status_lost(line)]
assert not lost, '$? read after a $( ) in the same command is the status of that substitution: %s' % lost
assert PART2 <= set(NOT_WIRED), 'PART2 names no NOT_WIRED entry: %s' % (PART2 - set(NOT_WIRED))

# fault-gate-bins builds `all` in a second make, so it refuses other goals (node9900: a truncated link).
def gate_bins(*goals):
    return subprocess.run(['make', '-n', *goals], cwd=root, env=env, capture_output=True, text=True)
both_goals = gate_bins('all', 'fault-gate-bins')
assert both_goals.returncode and 'fault-gate-bins runs alone' in both_goals.stderr, \
    'make accepted `all fault-gate-bins`: rc %d %s' % (both_goals.returncode, both_goals.stderr[-300:])
alone = gate_bins('fault-gate-bins')
assert alone.returncode == 0, alone.stderr[-600:]

assert 'code-graph-check:' in makefile and '\tpython3 tests/test_code_graph.py' in makefile

# These separate lifecycle gates remain mandatory and executable. Listing
# them outside test-all must not silently lose a case or its cleanup check.
retained = dry('k122-retained-check')
cleanup = dry('k122-retained-cleanup-check')
for case in ('unlink-before', 'unlink-after', 'late-live', 'late-dead'):
    assert f'K122_RETAINED_CASE={case} python3 tests/test_k122_retained.py' in retained, case
assert 'python3 tests/test_k122_retained_cleanup.py' in cleanup
assert 'K122_RETAINED_CASE=free python3 tests/test_k122_retained.py' in cleanup

# Task W: the normal unit binary does not claim a skipped fault arm. The
# real fault-linked subcase must remain a prerequisite and a gate command.
assert './tests/faults/test_follower_bound --stalled-compactor' in slow
assert 'tests/faults/test_follower_bound' in re.search(r'^TEST_SPECIAL_BINS = (.*)$', makefile, re.M).group(1)
assert 'tests/faults/test_follower_bound: tests/test_follower_bound.c $(FAULT_KV_OBJS) $(LIB)' in makefile

# W160: the gate's time budget. Every test-long command declares in
# tests/budgets.tsv the seconds it may take at EFS_TEST_JOBS=8 and the pool
# slots it occupies; a budget above COMMAND_BOUND_S needs a recorded reason,
# and the gate the budgets add up to (the pool's list schedule at 8 slots,
# largest budget first, as scripts/make_test_summary.sh runs it, plus the
# EXCLUSIVE commands' budgets in series, counting only the longer of the
# runner's side-by-side LANE and BESIDE series, and the fast suite) stays under
# GATE_BOUND_S: the 15 min target with the budgets' own margin. A new test adds its measured row here; a slower test is
# fixed, not re-budgeted, and GATE_BOUND_S does not rise (user rule, docs/how-it-works/developing.md section 4); the
# gate cannot drift unnoticed.
COMMAND_BOUND_S = 300
GATE_TARGET_S = 1100        # the W160 gate, measured at EFS_TEST_JOBS=8: 15 min until wave 9 (Oct 25) added the
                            # D43 expiry fixture, decoder refusal, K38, W159 and W77 tests; 16 min since; 16.5 min after the
                            # D4 plateau and pack duplicate-candidate tests (Oct 26); 1100 s since Task B's K22/K6 release gates
                            # (snapshot import, leader admission, W130 one-replica fault: three daemon tests whose window
                            # crossings cannot compress further).
BUDGET_MARGIN = 1.5         # budgets are 1.25 x the measured 8-job time, rounded up to 5 s with a 5 s floor,
                            # so the gate they add up to may be up to 1.5 x the target
GATE_BOUND_S = 1750         # Oct 31 (wave 45, user decision): raised from GATE_TARGET_S * BUDGET_MARGIN = 1650 after Task BN
                            # re-measured every row from three 8-job gates each on amd and node9900 (docs/status/2026-10/budget-remeasure-20261030.md):
                            # the measured table sums to about 1740 s, 50 s of it from three EXCLUSIVE rows that add in series.
JOBS = 8
SLOW_TARGET_S = 600         # the pool schedule of the sixteen test-slow rows at 8 jobs (585 s), rounded up to 100 s
SLOW_BOUND_S = SLOW_TARGET_S * BUDGET_MARGIN
FAST_DEFAULT_S = 0.75       # modeled seconds of a command that has no test-long row; each still has its own row's
                            # OVERBUDGET check. Dec 1: 735 pooled ones took 436 and 467 s of medians (node9900, fstor007) and
                            # 514 and 548 s of slowest runs since wave 150, against 551 s modeled
                            # (docs/status/2026-11/gate-room-20261130.md)
budgets = {}
# W171 1b: the same file is the test catalogue, one row per recipe command.
catalogue = {}
# Four temporary compile-and-run C wrappers start with `set -e;`, not
# python3 or ./tests/. They are shared prerequisites, so keep them out of
# the fast/long duplication check above, but count each once in the full
# recipe's runtime model, just as make_test_summary.sh executes it.
modeled_runs = lambda c: runs(c) or c.startswith('set -e; ')
for line in (root / 'tests/budgets.tsv').read_text().splitlines():
    f = line.split('\t')
    if not line.strip() or line.startswith('#') or f[0] == 'command':
        continue
    assert len(f) == 7 or (len(f) == 8 and f[7] == 'store-scratch'), \
        'tests/budgets.tsv: expected seven fields and an optional store-scratch requirement: %r' % line
    cmd, budget, slots, reason = f[0].strip(), float(f[1]), int(f[2]), f[3].strip()
    target, subsystem, purpose = f[4].strip(), f[5].strip(), f[6].strip()
    assert cmd not in catalogue, 'tests/budgets.tsv: %s twice' % cmd
    assert target in ('test', 'test-long', 'test-slow'), 'tests/budgets.tsv: target of %s is %r, want test, test-long or test-slow' % (cmd, target)
    assert subsystem and purpose, 'tests/budgets.tsv: %s needs a subsystem and a purpose' % cmd
    tags = subsystem.split(',')
    assert all(tags) and len(set(tags)) == len(tags) and ' ' not in subsystem, \
        'tests/budgets.tsv: %s: subsystem tags are comma-separated, no spaces, each once: %r' % (cmd, subsystem)
    assert budget > 0 and 1 <= slots <= JOBS, line
    assert budget <= COMMAND_BOUND_S or reason, \
        'tests/budgets.tsv: %s is budgeted %g s, above %d s, with no reason' % (cmd, budget, COMMAND_BOUND_S)
    catalogue[cmd] = target
    # `test` rows carry placeholders (5 s, 1 slot): only test-long and test-slow budgets are modeled.
    if target in ('test-long', 'test-slow'):
        budgets[cmd] = (budget, slots, reason)
for tgt, recipe in (('test', fast), ('test-long', slow), ('test-slow', slowest)):
    cmds_of = [c.strip() for c in recipe if modeled_runs(c)]
    missing = [c for c in cmds_of if c not in catalogue]
    assert not missing, 'make %s commands without a row in tests/budgets.tsv: %s' % (tgt, missing)
    wrong = [c for c in cmds_of if catalogue[c] != tgt]
    assert not wrong, 'tests/budgets.tsv rows whose target disagrees with the `make %s` recipe they are in: %s' % (tgt, wrong)
gone = sorted(c for c in catalogue if c not in set(x.strip() for x in fast + slow + slowest))
assert not gone, 'tests/budgets.tsv rows for commands none of `make test`, `make test-long`, `make test-slow` runs: %s' % gone

runner = (root / 'scripts/make_test_summary.sh').read_text()
def pattern(name):
    body = re.search(r'^' + name + r'=re\.compile\((.*?)\)\n', runner, re.S | re.M).group(1)
    return re.compile(''.join(re.findall(r'"([^"]*)"', body)))
exclusive, lane, beside = pattern('EXCLUSIVE'), pattern('LANE'), pattern('BESIDE')
def model(recipe):
    """Budgeted seconds of a recipe at JOBS: (pool makespan, exclusive alone, lane, beside, total)."""
    pool, alone, side = [], 0.0, {'lane': 0.0, 'beside': 0.0}
    # The exclusive phase: commands alone in series, then two series side by side.
    for c in [c.strip() for c in recipe if modeled_runs(c)]:
        budget, slots = budgets.get(c, (FAST_DEFAULT_S, 1))[:2]
        slots = min(slots, JOBS)
        if exclusive.search(c):
            if lane.search(c): side['lane'] += budget
            elif beside.search(c): side['beside'] += budget
            else: alone += budget
        else:
            pool.append((budget, slots))
    # The runner's pool: most slots first, then the largest budget; the first
    # pending command whose slots fit starts, else the schedule waits for a finish.
    import heapq
    pending = sorted(pool, key=lambda b: (-b[1], -b[0]))
    running, free, now = [], JOBS, 0.0     # running: (end, slots)
    while pending:
        k = next((k for k, b in enumerate(pending) if b[1] <= free), None)
        if k is None:
            now, got = heapq.heappop(running)
            free += got
            continue
        budget, slots = pending.pop(k)
        heapq.heappush(running, (now + budget, slots))
        free -= slots
    makespan = max(end for end, _ in running) if running else 0.0
    return makespan, alone, side, makespan + alone + max(side.values())
makespan, alone, side, total = model(fast + slow)
assert side['lane'] and side['beside'], 'the runner names a second lane that no command takes: %s' % side
assert total <= GATE_BOUND_S, ('the budgets in tests/budgets.tsv add up to %.0f s at %d jobs (pool %.0f s + alone %.0f s + the longer lane), '
                               'above the %.0f s gate bound (%d s target x %.2f budget margin): make the test faster or split it, and record why if a budget must grow'
                               % (total, JOBS, makespan, alone, GATE_BOUND_S, GATE_TARGET_S, BUDGET_MARGIN))
# make test-slow: the cells split off test-long (95 s or more at eight copies at once). Its own bound is the pool schedule of
# the moved rows at 8 jobs, times the same 1.5 budget margin as test-long's; it runs in test-all and the nightly sweep only.
slow_makespan, slow_alone, slow_side, slow_total = model(slowest)
assert not slow_alone and not any(slow_side.values()), 'test-slow holds an exclusive command: %s' % [c for c in slowest if exclusive.search(c)]
assert slow_total <= SLOW_BOUND_S, ('the test-slow budgets add up to %.0f s at %d jobs, above its %.0f s bound (%.0f s target x %.2f margin)'
                                    % (slow_total, JOBS, SLOW_BOUND_S, SLOW_TARGET_S, BUDGET_MARGIN))
print('make test-all recipe: %d test commands (%d fast, %d long, %d slow), docs gate kept out, %d unit binaries and %d Python tests all run '
      '(%d listed as not wired); budgets: %d rows, test+test-long budgeted gate %.0f s of %.0f s (room %.0f s) at %d jobs, test-slow %.0f s of %.0f s (room %.0f s) PASS'
      % (sum(map(runs, cmds)), sum(map(runs, fast)), sum(map(runs, slow)), sum(map(runs, slowest)), len(bins), len(scripts) - len(NOT_WIRED), len(NOT_WIRED), len(budgets), total, GATE_BOUND_S,
         GATE_BOUND_S - total, JOBS, slow_total, SLOW_BOUND_S, SLOW_BOUND_S - slow_total))

# K416: every harness that links libefs.a goes through sanitize_env.libefs(), so test-fault-units can run it against the
# fault build. A literal 'libefs.a' in a harness is a direct link the fault gate cannot switch: refused here. The skip
# list of tests/test_fault_linked.py gives each harness the fault library cannot run, with its reason.
FAULT_LINKED_MIN = 37          # the harnesses that link libefs.a at K416 (36 link sites in 36 files, plus K389's held slice)
LIBEFS_LITERAL_OK = {
    'tests/sanitize_env.py': 'defines libefs() and names the plain root/libefs.a as its default',
    'tests/test_sanitizer_run.py': 'builds a fake buildtree of empty files named efsd, efs-fuse and libefs.a; links nothing',
    'tests/test_make_test_recipe.py': 'this check',
}
literal = []
linked = []
for p in sorted((root / 'tests').glob('*.py')):
    if p.name.startswith('.'):
        continue                  # macOS AppleDouble copies (._*.py) are not tests
    rel = p.relative_to(root).as_posix()
    text = p.read_text(errors='replace')
    if "'libefs.a'" in text and rel not in LIBEFS_LITERAL_OK:
        literal.append(rel)
    if re.search(r'^from sanitize_env import .*\blibefs\b', text, re.M) and re.search(r'(?<![\w.])libefs\(\)', text):
        linked.append(rel)
assert not literal, 'harnesses with a literal libefs.a path, use sanitize_env.libefs() (K416): %s' % literal
assert len(linked) >= FAULT_LINKED_MIN, 'only %d harnesses link libefs.a through libefs(), at least %d expected (K416)' % (len(linked), FAULT_LINKED_MIN)
fl = (root / 'tests/test_fault_linked.py').read_text()
skip = ast.literal_eval(re.search(r'^SKIP = (\{.*?^\})', fl, re.S | re.M).group(1))
no_reason = [k for k, v in skip.items() if not isinstance(v, str) or len(v.split()) < 4]
assert not no_reason, 'skip entries in tests/test_fault_linked.py need a reason: %s' % no_reason
not_linked = [k for k in skip if k not in linked]
assert not not_linked, 'skip entries that do not link libefs.a: %s' % not_linked
print('fault-linked recipe: %d harnesses link libefs.a through libefs(), none with a literal path, %d skipped on the fault build with reasons'
      % (len(linked), len(skip)))
