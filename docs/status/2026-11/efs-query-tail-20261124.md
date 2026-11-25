# The `.efs` query tail in `d3-efs-load` (Task Q1, Nov 24)

**Verdict: cause found, fixed in the client, measured gone.** A finished `.efs` query is closed by the python command with a zero-limit page read whose error it swallows. The FUSE client refused that close `-EBUSY` whenever two `.efs` fetches were already in flight (`g_find_work >= 2`), so the server kept the export stream for its 60 s idle lease; a first page that gets BUSY alternates between the first two dual voters in id order (`query_snapshot_rpc`, `raft_dual_voter_conn`, `src/client/inode_rpc.c`; nodes 1 and 2 at 3 members, nodes 2 and 3 at 6 and 9, where only those two host both metadata groups), so 16 such streams on each of those two members (the table has 16 slots per member), about 32 leaks, make every new query wait until a lease expires. One full table costs a retry pause, not a stall. The client retries that BUSY for up to 8 s per FUSE callback and a query makes up to three callbacks: 8 s, 16 s, 24 s. It is not a snapshot, a leader change or load. Related: [Stage 2 rehearsal](stage2-rehearsal-20261124.md) (item 3 of "What blocks a freeze today" raised it), [stage 2 gates](../2026-10/stage2-gates-20261024.md).

- **Status:** FIXED on branch `claude/q1-efs-query-tail-027418` (client only; `src/client/efs_fuse/find_res.c`), not merged. The server side that turns a leaked stream into a 60 s outage is not changed here (it is in `src/server/raft_host.c`, owned by other sessions); proposal below.
- **Blocks alpha:** no (the gate passed: its query deadline was 30 s, now 8). It is a real stall of `.efs` under load, though, and D3 asks for bounded refusal behaviour.
- **Tested source:** devel `86a61fa18` plus this branch. Runs r1 to r5 are diagnostics (r1 uncommitted harness hook only; r2 to r5 add the temporary server and client log lines of `scripts/evidence/efs-query-tail/instrument.py` on a host copy, never committed). Runs r6 to r8 are the committed fix, commit `48093387bf0de4c1b112973aa6e313ebeb5350a3` (code identical to the later commits of this branch, which add only this page, the run script's trace switch and the graph).

## What happens (the chain, with the evidence of each link)

1. `.efs/find`, `ls`, `stats` run `result_pages` in `src/client/commands/command.py`. Each invocation draws a random 32-bit `nonce`, so its first page is a new identity and the server creates a **new session** for it (`query_page_acquire`, `src/server/raft_host.c:13205`). A first page with `limit > 0` is kept after the reply: the FUSE client has to answer LOOKUP, GETATTR and OPEN from the same stream.
2. The command ends with a close: it reads `.query/<name with limit 0 and the token>` (`command.py:91-95`) and `except OSError: pass`es the result, on the stated ground that "the bounded idle lease also cleans abandoned exports".
3. The close reaches `find_query_ensure` in `src/client/efs_fuse/find_res.c`, which answered `-EBUSY` at once, before any RPC, when two `.efs` operations were in flight in the mount (`if (g_find_work>=2) ... return -EBUSY`, line 66 before the fix). Four queriers on one mount make that routine. The command swallows it.
4. The unclosed session stays until `now - touched > 60000 ms` (`src/server/query_export_lease.h:20`). The table has 16 slots (`HOST_QUERY_PAGE_SESSIONS`, `raft_host.c:13162`); with none free and none matching, `query_page_acquire` returns `EFS_ERR_BUSY` (line 13228). The server logs it as `query-stage: stage=page-admission rc=-13`.
5. The client retries BUSY inside `query_snapshot_rpc` (`src/client/inode_rpc.c`: 16 attempts, `rpc_writer_retry_pause` 50 ms doubling to 800 ms) until the 8 s deadline `find_query_ensure` sets (`efs_client_rpc_set_deadline_ms(now+8000)`). Then the FUSE callback fails or, if a lease freed a slot meanwhile, succeeds late. LOOKUP, GETATTR and OPEN each can spend 8 s: the observed tails of 8 s, 12 to 16 s here and 24.7 s in the rehearsal (the 8 s deadline times three callbacks). `command.py:read_result` adds its own 8-attempt retry window on top of EBUSY.
6. All four queriers of the gate stall together (they share the table), and recover when leases expire: the stalls arrive as chains of 2 to 16 s queries, not as one slow query.

## Evidence

All on node9900, TCP, `loopback-3`, the gate's reduced fixture (200 static files, 8 writers, 4 queriers, 300 s load), run alone. Per-query log (`EFS_D3_QLOG`: end time, seconds, kind, rc) in `~/efs-artifacts/q1-20261124/rN/qlog.txt`; member logs in `rN/out/loopback/`. "Refusal" = a server `acquire-table-full` line inside the query's start to end window (`scripts/evidence/efs-query-tail/corr.py`).

| Run | Build | Queries | Over 1 s | Max (s) | Slow queries with a refusal in their window | Other counts |
| --- | --- | ---: | ---: | ---: | --- | --- |
| r1 | devel, uninstrumented (the only clean baseline) | 15458 | 68 | 15.248 | not logged | |
| r2 | devel + server log | 13996 | 70 | 16.004 | 69 of 70 | 582 table-full refusals |
| r3 | devel + server and client log | 20767 | 25 | 16.074 | 25 of 25 | 264 table-full; 245 client fetch-cap refusals; 31199 closes served |
| r5 | devel + log with the refused request's kind | 18629 | 39 | 12.006 | 39 of 39 | 274 table-full; **114 closes refused by the client cap**, 114 fetches refused; **88 leases expired** (plus up to 16 still held at the end) |
| r4 | fix + log | 24786 | 0 | 0.113 | | 0 table-full, 0 lease expiries (the fixed client logs only `close-over-cap`, so the absence of `find-work-busy` lines in r4 is not a count of refused fetches); **90 closes admitted over the cap**; 37298 closes served, all rc 0 |

The table dump of r3 at the first refusal: `busy=1 idle=15 max_idle_ms=42982`, later `busy=0 idle=16`: every slot is an idle, never-closed session. r5 gives the missing link: the closes the client refused (114) match the leases that later expired (88 + the 16 slots still held when the run ended). r4 is the intervention: with closes exempt from the cap there is no refusal at all although 90 closes arrived while two fetches were in flight; each of those would have leaked a slot, 18 per minute, more than the table holds.

Clean measurement of the fix, three runs from commit `48093387bf0de4c1b112973aa6e313ebeb5350a3` (no log lines but `EFS_D3_QLOG`; `EFS_QUERY_STAGE_TRACE` off; build `q1-fix`, `efsd` sha256 `283b01942eb6e4ab…`, `efs-fuse` `cb3587b61f59c073…`, gcc 11.5.0, node9900, no other `qualify.py`/`ior`/gate process, load average (1 min) at start 5.6/6.0/5.3 from my own previous run):

| Run | Queries | Over 1 s | p99 (s) | Max (s) | I/O max (s) | Gate d3-efs-load |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| r6 | 25013 | 0 | 0.0619 | 0.183 | 0.216 | PASS |
| r7 | 23654 | 0 | 0.0624 | 0.172 | 0.217 | PASS |
| r8 | 24787 | 0 | 0.0619 | 0.192 | 0.260 | PASS |

Before: max 15.2, 16.0, 16.1, 12.0 s over four runs (r1, r2, r3, r5; the rehearsal's own solo run 13.8 s) and 25 to 70 queries over 1 s in each. After: none over 0.2 s in 73,454 queries. Each run's driver also prints `identity FAIL` (my host builds name the commit only in `build=`, not in the version string the identity gate matches; the d3 verdict is unaffected).

## Why the gate passed

`d3-efs-load` counts a query as over its deadline only above `d3_query_deadline_s` = 30 when the tail was found, 8 since this change (`scripts/qualify_matrix.json:89`); `scripts/stage2_helpers.py` retries BUSY (`querier`) and fails only when one kind is refused for more than 30 s. The worst case here is three 8 s callbacks, 24.7 s: inside the bound, so PASS with a 25 s tail.

## Gate runs with the fix at 6 and 9 members, and the new deadline

Purpose: the lead's request to propose a lower `d3_query_deadline_s` from data. Head `be1876dab` (full id `be1876dabd44243bddc48a38568da8c18dc4ee17`, host build, `build=q1b-be1876dab`), node9900, TCP, buffered I/O, `d3-efs-load` only (plus `identity`, which prints its known cosmetic FAIL, so each driver `rc` is 1; the d3 gate PASSED in all six), `EFS_D3_QLOG` per-query log. Reproduce: `CAND=<full id> TREE=<built tree> TOPO=loopback-6 bash scripts/evidence/efs-query-tail/run_d3.sh <tag>` (and `loopback-9`), three times each, one after the other, alone on the host. Raw: `g-loopback-*` in the raw directory, listed in `SHA256SUMS`.

| run | start load (1 min) | queries | longest | over 1 s | gate |
|---|---|---|---|---|---|
| loopback-6 r1 | 0.56 | 24,628 | 0.102 s | 0 | PASS |
| loopback-6 r2 | 2.27 | 24,732 | 0.101 s | 0 | PASS |
| loopback-6 r3 | 3.37 | 25,620 | 0.092 s | 0 | PASS |
| loopback-9 r1 | 6.09 | 24,933 | 0.102 s | 0 | PASS |
| loopback-9 r2 | 5.16 | 24,702 | 0.346 s | 0 | PASS |
| loopback-9 r3 | 5.23 | 24,876 | 0.102 s | 0 | PASS |

Company: none. P1 had stopped (its screens gone, load 0.56 at the first start, `start.txt` lists no other qualify, ior or make-test process in every run). Start loads of r2 onward are the 1-minute average still carrying the tail of my own previous run, not other work. The longest query in all six runs is 0.346 s, no query is over 1 s.

Decision: `d3_query_deadline_s` goes from 30 to 8 (`scripts/qualify_matrix.json:89`, the `deadlines_s.d3_query` text at `:973`, the default in `scripts/qualify.py:107`), one callback's deadline. 8 s still lets the gate see any stall of one callback and no longer hides three of them in a row (24.7 s). It is a lower bound only. Not shown: that an unfixed build fails at 8 s (it did not run with 8 here; the unfixed tails of 12 to 16 s in r1 to r5 are above it).

## Do D42 and D3 allow it?

- **D42** (Oct 24) has no decision about `.efs` latency. D43 (Oct 25) says `.efs` ships and "`.efs` under load is qualified (D3)".
- **D3** here is the checklist item (`docs/status/alpha-1.0-2plus1-checklist.md:1768`, "bounded refusal/retry behavior"), not the REAP gate row of the same number in `decisions.md`. A refusal that can last 24 s with the system idle apart from the queries themselves is bounded (by 3 x 8 s) but nothing in D3 or D42 accepts it as the intended behaviour; D4's rule applies by analogy ("diagnose repeated stalls rather than relaxing tests"). The 30 s gate bound is a limit that was chosen before the stall was known; it was not raised or lowered here.

## The fix

`src/client/efs_fuse/find_res.c`, `find_query_ensure`: the fetch limit does not refuse a close (`command.token && !command.limit`), because a close does no scan: the server only clears the session. Fetches and continuation pages (token set, limit above 0) stay capped.

Test, `tests/test_find_res_interface.c`, case `close_is_not_refused_at_fetch_limit` (its own command in the Makefile and a row in `tests/budgets.tsv`): with two fetches parked, a third fetch and a continuation page answer `-EBUSY` with no RPC, and the close is sent. On node9900 against the unfixed `find_res.c`: fails (`close_is_not_refused_at_fetch_limit: Assertion stat_size(300, shut, &size) == 0 ...` aborts); against the fix: passes. Mutants of the fix (`scripts/evidence/efs-query-tail/mutants.sh TREE`, output `post/mutants-merged.log` in the raw directory), all killed by an assertion of this case (rc 134; the probes of the case run on a thread whose RPCs never park, so a wrongly admitted request fails the assert instead of hanging; `post/mutants.log` is from the earlier version of the test; `post/mutants-merged.log` is the rerun on the merged head `be1876dab`: the fix passes (rc 0), all four mutants fail with rc 134, no hang). A hung test would not be stopped by the 5 s budget at `make test`: `scripts/make_test_summary.sh` kills at max(900 s, budget) and a budget only prints OVERBUDGET.
Mutants: `close_only = command.token` (continuation pages exempt), `close_only = !command.limit` (a fetch exempt), `close_only = 0` (the old behaviour), and dropping the `!close_only` term of the cap.

## Server side: evict the least recently touched idle stream (D62, Nov 25)

Branch `claude/q1-k169-evict`. D62 (user, Nov 24): "Evict the oldest idle .efs query stream when a server's table is full?" "Yes, evict".

What changed, all in `src/server/raft_host.c`:

1. `query_page_acquire`: when the table has no free slot and the request is a fresh first page (no token, limit above 0), the idle (not busy) slot with the smallest `touched` is cleared and reused; ties go to the lowest slot. A busy stream is never chosen (all busy: BUSY as before). A close, a continuation or a repeated first page never evicts. A later page of the evicted stream finds no session and answers `EFS_ERR_STALE`; its close answers OK. The evicted catalog is freed after the lock is dropped, once. The clock is now read under the lock (it was read before; a release stamping `touched` in between made `now - touched` wrap, so a just-touched idle stream looked expired).
2. A close whose reply admission is refused now clears its session (`query_refused_clear`; before, `created=0` kept it, the close was pinned and never retried).
3. Two `query-stage` lines (with `EFS_QUERY_STAGE_TRACE=1`): `page-lease-expired` (count in `before`, in `query_page_acquire` and `query_page_sweep`) and `page-evicted` (idle ms in `elapsed_ms`, age ms in `before`).

Tests: `tests/test_query_page_sessions.py` (production slice with a fake clock; 9 cases and 9 mutants, every mutant must abort): oldest-touched eviction, re-touch protects, ties to the lowest slot, busy oldest survives, all busy gives BUSY with nothing evicted, close or continuation of a missing token or a first page against an all-busy table never evicts, a refused close (behavioural: the helper decides, the handler uses it), a full table with one expired slot gives one expiry and no eviction, expiry counted inside acquire, an evicting acquire racing a late close of the same token over 300 rounds (the stub aborts on a second free), and the clock-under-lock order (asserted on the source: the fake clock has no seam between a read and the lock). Mutants: evict a busy slot, evict the newest, ties to the highest slot, evict on any request, evict on a continuation, evict although a slot is free, drop `empty=victim`, keep the session of a refused close, never evict. 40 of 40 runs pass on fstor007 (gcc, 96 cores) and 300 of 300 on the Mac loop.

Limits (D62's accepted cost):

- An "idle" stream can be one a slow consumer still wants (a command paging into `less`); when 17 commands page on one member at once, the least recently touched one is evicted first and its next page fails: the server answers STALE, the client maps that to EIO, and the user of a paged command sees `efs command: [Errno 5] Input/output error: '<page path>'` (exit 1; message form from the source, not captured), not "stale". `command.py:read_result` retries ESTALE at most 8 attempts (under 0.7 s) and then raises `OSError`, which `run` prints as `efs command: ...` with exit 1 (read in the source; the leak run below also reads the continuation of every leaked token, see `leak_continuation`).
- The table is one per member, shared by every mount and user. There is no minimum idle age and no knob: a stream idle for milliseconds between two pages can be evicted when more than 16 multi-page queries run on one member.
- A client looping first pages now evicts other users' idle streams; before, everyone waited for its leases.
- LOOKUP, GETATTR and OPEN re-send the same first page (`find_res.c`); an eviction between them gives a new capture and token (a 60 s expiry could already do that).
- Eviction counts are log lines, not a metric.

Leak check (a gate with a deliberate leak): `EFS_D3_LEAK=N` (`run_d3.sh`: `LEAK=N`) makes `h_d3` open N first pages of `find q0` and never close them, and records `leaked_streams`, `leaked_by_member` (the serving node id is the token's high byte), `leak_errors` and, after the load, `leak_continuation` (what the next page of each leaked token answers). `scripts/evidence/efs-query-tail/leak_table.py RUNDIR fixed|unfixed` prints the verdict: on the fixed server no query over 1 s and some `page-evicted`; on devel `ec999268e` queries must stall (over 1 s) and no eviction exists.

Leak runs (node9900, TCP, `loopback-3`, `d3-efs-load` with `EFS_D3_LEAK=36` and `EFS_QUERY_STAGE_TRACE=1`, alone: `start.txt` lists no other process; start load 1.45 / 1.85 / 1.90, screens none but mine; all three taken in the slot P1 handed over, Nov 25 11:08 to 11:37 local). Binaries: the unfixed server is devel `ec999268e` (`raft_host.c` of devel), the fixed one is `9846ce0ce` (full id `9846ce0ceb7a80c1481684c9f4b88ca6bc25c1c0`); both `d3_query_deadline_s` 8.

| run | leaked pages (by member) | queries | longest | over 1 s | page-evicted / lease-expired | gate |
|---|---|---|---|---|---|---|
| devel server, leak 36 | 32 (n1 16, n2 16; 4 refused BUSY) | 22,672 | 24.008 s | 9 | 0 / 0 | FAIL: `refused BUSY for 8.0 s`, queries of 8 to 24 s |
| `9846ce0ce`, leak 36 | 36 (all on n1) | 24,178 | 0.172 s | 0 | 24 / 4 | PASS |
| `9846ce0ce`, no leak | 0 | 24,954 | 0.093 s | 0 | 0 / 0 | PASS |

`leak_table.py` says PASS `unfixed` and PASS `fixed`: the check sees the problem on the old server and the fix removes it. On the old server the leak filled exactly the two members a first page alternates between (16 + 16, the rest refused), as the dual-voter walk predicts, and the queries stalled 8 to 24 s until the leases expired. With the fix the same 36 leaks all land on member 1 (each fresh page evicts an idle stream instead of being refused), and no query exceeds 0.17 s. The next page of every leaked token (36 of 36 on the fixed server, 32 of 32 on the old one, read after the load, when every stream is evicted or expired) fails with `EIO` at once: the client maps the server's STALE to EIO, which `command.py:read_result` does not retry (it retries only EAGAIN, EBUSY and ESTALE), so `.efs` commands print `efs command: ...` and exit 1 without a stall. D62's "the command reports an error" holds. Not run with the old server at 6 and 9 members, nor the fixed one: the dual voters there are nodes 2 and 3, the same walk.

## Reproduction

Prerequisites: the ORCD helper, node9900, the repo at this branch, gzip-copied to the host and built there (`make -j16 efsd efs-fuse efs-mgmt tests/faults/efsd EFS_GIT_ID=<full commit> EFS_FUSE_PREFIX=/data1/efs/deps/libfuse`, TMPDIR under /tmp). Then, in `screen` with `SCREENDIR=$HOME/.screen`, one run takes about 9 minutes and about 1.2 GiB of scratch:

```bash
CAND=<full commit id> TREE=<built tree> PB=21540 PPB=21500 scripts/evidence/efs-query-tail/run_d3.sh r1
python3 scripts/evidence/efs-query-tail/corr.py ~/efs-artifacts/q1-20261124/r1      # counts, refusal correlation
python3 scripts/evidence/efs-query-tail/slow.py ~/efs-artifacts/q1-20261124/r1 2    # every query over 2 s, stalls, member-log lines
```

- `scripts/evidence/efs-query-tail/run_d3.sh`: runs `qualify.py run ... --gates identity,d3-efs-load` on `loopback-3` with `EFS_D3_QLOG` (the per-query log hook added to `scripts/stage2_helpers.py`); `TRACE=1` also sets `EFS_QUERY_STAGE_TRACE=1` (server stage lines). To see the unfixed behaviour use a tree without the fix (devel `86a61fa18`); to see the fix use this branch.
- `scripts/evidence/efs-query-tail/instrument.py TREE`: temporary diagnostic lines on a host copy of `src/server/raft_host.c` and `src/client/efs_fuse/find_res.c` (table-full refusals with the slot census, lease expiries, closes with their rc, closes refused or admitted over the cap). Never build it into a candidate.
- `scripts/evidence/efs-query-tail/slow.py` and `scripts/evidence/efs-query-tail/corr.py`: the analysis above (python 3.9).
- `scripts/evidence/efs-query-tail/leak_table.py RUNDIR fixed|unfixed` and `LEAK=36 TOPO=loopback-3 CAND=<full id> TREE=<tree> scripts/evidence/efs-query-tail/run_d3.sh TAG` with `TRACE=1`: the leak check of the server side, the old server first (see above).
- `scripts/evidence/efs-query-tail/mutants.sh`: rebuilds `tests/test_find_res_interface` for the fix and for each mutant of the close exemption (expected: fixed rc 0, every mutant rc 134 or 124).
- Expected on the unfixed tree: queries of 4 to 16 s in chains, `acquire-table-full` lines, `find-work-busy close=1` lines; on the fixed tree: max under 0.2 s, none of those lines. Cleanup: `~/bin/edelete --force --delete /tmp/efs-q1-*`, stop screens by exact pid.
- Raw: `~/efs-artifacts/q1-20261124/` on the shared home (r1 to r8 and the six `g-loopback-*` gate runs: `qlog.txt`, `driver.log`, `out/` with the member logs, `build*.log`, `SHA256SUMS`, 905 files, 165 MiB, sha256 of the sums file `b6cec212663dea6691baaacef1f5d01b3b4b7182a28788cb3d5e3ef781b497ca`; the K169 leak runs are `k169n-leak-unfix`, `k169n-leak-fix` and `k169n-clean-fix` there, and the builds and unit-test logs of the server change are in `~/efs-artifacts/q1k-20261125/` (24 files, sums-file sha256 `da6e66a2359c44da1421d2d60bc4521993692aa6e101c3eb3e4d291ab68393da`); an earlier set of three leak runs (16 leaks only on one member, and two overlapped by other sessions) was discarded). Not committed. Host trees, run directories and screens were deleted.

## Checks on the fix head (node9900, `48093387b`, Nov 25 00:06 to 00:13 UTC)

`make -j16 all` rc 0, `make -j16 efsd` rc 0, `make test` rc 0 (the new case runs as its own command and inside the whole binary), `python3 tests/test_make_test_recipe.py` rc 0, `python3 scripts/gen_settings.py --check` rc 0, `EFS_SAN_ONLY=find_res_interface bash tests/sanitizer_check.sh tsan` PASS and `asan` PASS. On the Mac: `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py` PASS, `make docs-check` (below). Logs: `post/` in the raw directory. The host load during `make test` was 12 (my own 8-job run).

## `make test` on the merged head (node9900, Nov 24 22:00 to 22:2x local)

On `be1876dab` plus the deadline change, `make test` first stopped at `tests/test_concurrent_create_observer.py` (stale hash pin of `tests/posix/posix_suite.py` in `scripts/soak/concurrent_create_observer.py`), and `tests/test_make_test_recipe.py` failed on two commands without a `tests/budgets.tsv` row (`tests/test_truncate_capture.py`, `tests/test_soak_roundtrip_phase_only.py`). Both are on plain devel `d8c094684` too (not caused by this branch) and are fixed on the wave 124 branch. With those two applied in the scratch host tree only (not committed here), `make test` rc 0 (`post/make-test-k2.log`); the first run is `post/make-test-final.log`. The scratch tree and screens are deleted.

## `make test` on the K169 head (fstor007, Nov 25 13:47 local, after S6 released the host; not a timed run)

Head `d01753415` (code `9846ce0ce` plus devel `c7d50db65`), tree = `~/efs-s4-src.tgz` plus the `git diff --binary f6704c81d..HEAD`, `make -j32 all` rc 0, `make test` rc 2 and `make -k test` the same: one failing command, `python3 tests/test_stage3_getchunks_proofs.py` (a devel test from the Stage 3 tooling: its compile of `server_raft_host_getchunks` on this host's gcc stops at `-Werror=unused-but-set-variable` for `need`, four places). It fails identically with devel's own `raft_host.c` swapped in, so it is not this branch. The 40 commands after it in `test-wb-runtime` ran by hand: all rc 0; every other target passed under `-k`. `python3 tests/test_make_test_recipe.py` rc 0, `python3 scripts/gen_settings.py --check` rc 0. Logs: `mt-final.log`, `mt-k.log`, `rest.res` in `q1k-20261125/`.

## Not checked

- RDMA and distinct hosts: only TCP loopback was run (3 members in the diagnosis, 6 and 9 for the deadline). The rehearsal's low tails at RDMA 3 and 6 (1.6 s, 0.28 s) fit a different timing of the same leak, not shown.
- Other sources of an unclosed stream, known and not fixed here (server side, `src/server/raft_host.c`): (a) server reply admission refuses a close: `server_raft_host_query_page` ends in `query_page_release(session, created)` with `created=0` on a close, so the session is kept; the close is pinned to its owner, not retried, and the command swallows the error; (b) a first page whose session exists but whose command never learns the token (OPEN refused by the cap for 8 s, command killed, Ctrl-C). A reply lost after the server created the session is the same shape. In r4 no lease expired in 300 s, so none occurred there; none was provoked.
- The pre-existing behaviour that a repeat of the same identity within the lease is answered from the retained session (not a fresh capture); not examined.
- The full `tests/sanitizer_check.sh` lists and `make test-all`: only the `find_res_interface` entry was run under TSan and under ASan/UBSan (both PASS, `EFS_SAN_ONLY=find_res_interface`), because that is the one product file changed. Not run: distinct-host gates. The new python scripts were `py_compile`d on node9900 (python 3.9).
- A K row: not added (the coordinator's). Proposed text in the report of this task.
