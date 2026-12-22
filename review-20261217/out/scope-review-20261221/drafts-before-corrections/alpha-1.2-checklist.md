# Alpha 1.2 checklist

## Fix open

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K126](k/K126.md) | OPEN | no | D164 | The guard for any nlink; unlink waits for a definite outcome (D152) instead of EBUSY at 38 s; rename, link, rmdir, mkdir checked, one cell per uncovered call. |
| [K213](k/K213.md) | OPEN | no | D164 | the k122 case: a fix in code or three green runs on the candidate's host (wave 672); the other four stay parked (D67). |
| [K342](k/K342.md) | OPEN | no | D164 | Fix the REPORT wait and fsync failure paths, then verify no REPORT held past the batched-wait bound (~4 s, healthy), no fsync() EIO outside K370's condition, EIO inside it counted (L35); then 36 runs. |
| [K353](k/K353.md) | OPEN | no | D158 | Preserve EMFILE/ENFILE on startup and exercise the mapping under a low descriptor limit. |
| [K374](k/K374.md) | OPEN | no | D164 | Review conditions a–e, then land B plus write age with the red-before case, ASan and a named plan line. |
| [K376](k/K376.md) | OPEN | no | D164 | Folded into K374's fix (fable): send 0 so the member stamps its own clock; red-before with a faked process clock, no host clock change; a plan line when its cases exist. |
| [K377](k/K377.md) | OPEN | no | D164 | Before code: where the max rule came from (decision id or none) and where the member keeps when an explicit time was set; then in K374's fix, with the XFS comparison script. |
| [K382](k/K382.md) | OPEN | no | D164 | Second-apply cells green on devel first; late-aborted-copy cell; commits 1-4 in the times change, each through ASan units and test_compare; the P sentence. |
| [K387](k/K387.md) | OPEN | no | D164 | Close the residual connection-cap cases with matched controls, dial/refusal attribution and rebuild/recovery coverage. |
| [K398](k/K398.md) | OPEN | no | D164 | where the watermark lives, every writer of it, and whether each can bring it back lower (see Item); architecture.md corrected. |
| [K400](k/K400.md) | OPEN | no | D129 | a model case for several requests in flight per file, then the capability back on, with the price cells as the measure. |
| [K401](k/K401.md) | OPEN | no | D158 (part A in 1.1) | part A in 1.1 (D157, D158), the rest in 1.2: the trigger by source (maybe_prefetch and the size test, beside K265's streak rule); a member-side count on a real cluster. |
| [K403](k/K403.md) | OPEN | no | D164 | Close the once-per-description and path-map findings, including lost_note, REPORT-drop EIO, double counting and forced-unmount wend==0. |
| [K404](k/K404.md) | OPEN | no | Dec 14 row placement | Log the selected RDMA device and fallback in member and mount logs. |
| [K412](k/K412.md) | OPEN | no | D164 | the red; then a barrier-free time-only record published with the next REPORT on times-fix's age mechanism (age 0 = member's now), after times-fix lands; a client-clock stamp is not a fix (K376). |
| [K417](k/K417.md) | OPEN | no | D164 | the caller map naming the wait for each tier; no fix before that. |
| [K423](k/K423.md) | OPEN | no | D164 | pack on arrival or pace small creates to the packer; the ENOSPC case shown on a mount; conditions per figure. |
| [K425](k/K425.md) | OPEN | no | D164 | a reproducer (umount, then mount at once, in a loop) and the fix, either in efs_stop_start or by umount waiting for the exit. |
| [K429](k/K429.md) | OPEN | no | D164 | bounded, paced retry with a cell counting retries per second under a permanent admit failure (red-before on base). |

## Verification owed

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K005](k/K005.md) | VERIFY | no | D164 | Cell owed: the fence script enumerates every session-owned mutating entry point, each refusing an UNREGISTERED or FENCED epoch on a mount. Hardware-RDMA k05 groups; a candidate run. |
| [K012](k/K012.md) | VERIFY | no | D164 | The historical trigger, still unisolated; and the candidate run. All four combinations are run (wave 1002 cells and the netem arm; see Dispositions). |
| [K015](k/K015.md) | VERIFY | no | D164 | Lost-reply mode on distinct hosts, a cold-remount read, the historical W52 A/B. Batch R passed W52 20k and step-down 8k on distinct hosts, TCP and RDMA, 12 of 12. Kill modes: K110. Blocks alpha. |
| [K020](k/K020.md) | VERIFY | no | D164 | Real-host capacity and protection-debt acceptance: a lane 2 cell on distinct hosts, 3 to 8 members: status and df equal the 3-of-N bound; a full member creates no silent debt. |
| [K048](k/K048.md) | VERIFY | no | D164 | Cell owed (near the top of its lane): tests/test_w130_dir_fault.py with individually fsynced names and a live cross-group migration, exact set compared. W130 storm gate; K74 ORCD listing. |
| [K062](k/K062.md) | VERIFIED | yes | D164 | The live byte check (tests/live/bb_overlay_authority.py:102-115) wired as a gated cell (lane 1); test_map_fresh_open named on the plan line. |
| [K075](k/K075.md) | VERIFY | no | D164 | a mounted cell linking a confirmed cross-group route to a correct readdir() and stat() (lane 1); tests/test_dir_migrate_route.py covers the hop bound and no replan. |
| [K106](k/K106.md) | VERIFIED | yes | D164 | Cell owed: a blocking flock wait on a mount while one member hangs; whether it ends at 30 s and its errno (WAIT bypasses the cut: inode_rpc.c:1191-1199, 1339, 4160-4167). A 30 s error: to fable. |
| [K109](k/K109.md) | VERIFY | no | D164 | The S2 method gate with clean unmounts during the stall at production caps; distinct hosts (the fix ran on xorinox with three private members on loopback). |
| [K113](k/K113.md) | VERIFY | no | D164 | 512 MiB snapshot window, distinct hosts, RDMA; whether a member converges while the leader moves to newer images (a late ack for an older one is dropped); FAIL: K119. |
| [K122](k/K122.md) | VERIFY | no | D164 | sticky g_wb.err; refusal visibility; mounted refusal test; throughput; which wait makes one multi8 writer lose rounds for 8 to 12 s on fcstor hosts (Dec 21). |
| [K130](k/K130.md) | VERIFY | no | D164 | Mounted cell owed (reachability unproven): a leader change during the first REPORT pull. The first REPORT of a rewrite should carry the right base (fsync 5.3 ms against 2.0 ms). |
| [K170](k/K170.md) | VERIFY | no | D164 | Truncate ENOMEM site not located at d86d58e98: the cell first locates it or drops the claim. Candidate run, ior shape. At the deadline write() EAGAIN, fsync()/close() EIO. NUL bytes: K191. |
| [K217](k/K217.md) | VERIFY | no | D164 | the give-up is hook-forced (real stuck flush not provoked); a given-up multi-chunk set and a revoked delegation (K236) need own cases. K201: failed bytes below size. |
| [K220](k/K220.md) | VERIFY | no | D164 | 4 KiB by 8 processes: non-root 0.942 of uid 0, the held-mode read takes `idx_mu` per write(); decide after K224 changes that lock. A mount by real root. Limit: a root remount removing nosuid. |
| [K224](k/K224.md) | VERIFY | no | D164 | Mounted cell owed: a sanitized client from a Linux clang build. By reading only: the lock hold added to the chunk-growth check on the store path (no check there). |
| [K261](k/K261.md) | FIXED | no | D123 and D95 Dec 13 amendment (Kind still says 1.1) | Run the candidate. Coverage gaps include a leader change or member stop with a batch in flight, non-admitted tickets under load, and more than four members on one host. |
| [K273](k/K273.md) | VERIFY | no | D164 | a counter at the append flush's room-wait deadline, shown to print, then the load cell on a larger host under the K329 40-fdatasync load. RDMA, direct I/O, sanitized client. |
| [K300](k/K300.md) | OPEN | no | D164 | The candidate run of the OR group (VERIFIED); intel1 over TCP stays marginal (3 of 6), a host-capacity statement for the user. |
| [K341](k/K341.md) | VERIFY | no | D164 | A leader pass that holds the host mutex 400 ms or more still times out its reads; decided by the K342 rerun with K367 and K369. |
| [K347](k/K347.md) | OPEN | no | D164 | The K342 rerun on the K369 head decides the three stage=put failures; the s11 append-lock kind is fixed (wave 606). Then s17b and content. |
| [K349](k/K349.md) | OPEN | no | D164 | The same series on the K342 fix head. Still red there: a statement to the user about three members on one NVMe at load 12-17 on 8 CPUs. |
| [K367](k/K367.md) | VERIFY | no | D164 | A qualification run; the K342 session's natural-election series on the fixed head (the cell shows no errno, so it does not show the `EIO` gone). |
| [K369](k/K369.md) | VERIFY | no | D164 | the K342 rerun with K367; merged-head lists, storms and `make asan-check` are done. |
| [K378](k/K378.md) | OPEN | no | D164 | The K342 rerun's member-log counts (degraded acks, rebuild PUT failures, time to rebuilt, fsync() EIO on a degraded file); no separate series (fable). |
| [K393](k/K393.md) | VERIFY | no | D164 | Which deadline (constant, value, where set); for a sample of the 2,025 single-attempt cases, how long the third member took to answer that PUT and where. No deadline is raised as a fix. |
| [K397](k/K397.md) | OPEN | no | D164 | K395's cause (this row's EIO); the retry figures for the title's minutes; the overshoot past 30 s goes to K417. |
| [K399](k/K399.md) | VERIFY | no | D164 | the user's merge yes for claude/k399-check-quorum f3aaaafa0; the mounted face (no hook yet) and the effect on K367 after. |
| [K426](k/K426.md) | OPEN | no | D164 | rerun test_b6_room_claimant alone in a loop on one host to get the rate; trace which claim succeeded and whether the bytes fit. |
| [K427](k/K427.md) | OPEN | no | D164 | the path K89's fix does not cover, or a regression; per-call samples, and leader placement held the same between TCP and RDMA. |

## Limits documented in 1.0 and follow-up

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K356](k/K356.md) | OPEN | no | D141 | Prove the journaled reclaim path returns space after deletion under ENOSPC (L43). |
| [K388](k/K388.md) | OPEN | no | D157 (D154–D156) | Close APPEND-4A and P.1/P.2 together, including option B ordering and the two-mount mounted cases. |
| [K389](k/K389.md) | OPEN | no | D164 (supersedes D128) | Design to fable (what is pinned, who releases it, what a resumed member does with a held REPORT, wire change or not); the red-before test; the fix; the P sentence without the exception. |
| [K402](k/K402.md) | OPEN | no | D157 (D133, D150) | Qualify automatic fencing for silent sessions and ensure blocked calls resolve within D64. |
| [K422](k/K422.md) | OPEN | no | D166 item 3, then named remainder | Close remaining small-file zero-payload waste after the 1.1 all-zero fragment change, using the row’s size cases. |
| [K424](k/K424.md) | OPEN | no | D166 item 7, then named remainder | Trace extra GETCHUNKS and GETATTR and rerun separate-file reads after the 1.1 reader work. |

## Already verified

| Row | State | Blocks alpha | Release basis | Evidence |
|---|---|---|---|---|
| [K274](k/K274.md) | VERIFIED | no | D123 and D95 Dec 13 amendment (Kind still says 1.1) | Candidate 3 and wave 1194 mounted evidence. The row records gate exclusions and links [K284](k/K284.md). |
