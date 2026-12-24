# Alpha 1.2 checklist

The 76 entries cover fixes, verification, limits with follow-up and completed obligations assigned to Alpha 1.2 by the latest decision or K-row disposition.

## Fix open

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K126](k/K126.md) | OPEN | no | D164 | The guard for any nlink; unlink waits for a definite outcome (D152) instead of EBUSY at 38 s; rename, link, rmdir, mkdir checked, one cell per uncovered call. |
| [K213](k/K213.md) | OPEN | no | D164 | Fix the K122 case or pass its focused regression on the candidate host. Keep the repetition batch in the D168 beta gate and the other four cases parked under D67. |
| [K342](k/K342.md) | OPEN | no | D164 | Fix REPORT waits and fsync failures, then pass one focused regression cell covering the batched-wait bound and the L35/K370 EIO boundary. D168 carries the 36-run series to beta. |
| [K353](k/K353.md) | FIXED | no | D158 | Preserve EMFILE/ENFILE on startup and exercise the mapping under a low descriptor limit. |
| [K374](k/K374.md) | OPEN | no | D164 | Review conditions a–e, then land B plus write age with the red-before case, ASan and a named plan line. |
| [K376](k/K376.md) | OPEN | no | D164 | Folded into K374's fix (fable): send 0 so the member stamps its own clock; red-before with a faked process clock, no host clock change; a plan line when its cases exist. |
| [K377](k/K377.md) | OPEN | no | D164 | Before code: where the max rule came from (decision id or none) and where the member keeps when an explicit time was set; then in K374's fix, with the XFS comparison script. |
| [K382](k/K382.md) | OPEN | no | D164 | Second-apply cells green on devel first; late-aborted-copy cell; commits 1-4 in the times change, each through ASan units and test_compare; the P sentence. |
| [K387](k/K387.md) | FIXED | yes | D164 | Close the residual connection-cap cases with matched controls, dial/refusal attribution and rebuild/recovery coverage. |
| [K395](k/K395.md) | OPEN | no | K-row Owed / review #3649 | Show the full member's connections in both shapes; red cell with control; then peer admission in efsd.c. K397 depends on this investigation. |
| [K398](k/K398.md) | FIXED | yes | fable, Dec 23 | where the watermark lives, every writer of it, and whether each can bring it back lower (see Item); architecture.md corrected. |
| [K400](k/K400.md) | OPEN | no | D129 | a model case for several requests in flight per file, then the capability back on, with the price cells as the measure. |
| [K401](k/K401.md) | OPEN | no | D158 (part A in 1.1) | part A in 1.1 (D157, D158), the rest in 1.2: the trigger by source (maybe_prefetch and the size test, beside K265's streak rule); a member-side count on a real cluster. |
| [K403](k/K403.md) | FIXED | no | D164 | Fix the stuck write-back error and pass both failed mounted cases, refused-discard and put-fails. Close the once-per-description and path-map findings, including lost_note, REPORT-drop EIO, double counting and forced-unmount wend==0. |
| [K404](k/K404.md) | FIXED | no | Dec 14 row placement | Log the selected RDMA device and fallback in member and mount logs. |
| [K412](k/K412.md) | OPEN | no | D164 | the red; then a barrier-free time-only record published with the next REPORT on times-fix's age mechanism (age 0 = member's now), after times-fix lands; a client-clock stamp is not a fix (K376). |
| [K417](k/K417.md) | OPEN | no | D164 | the caller map naming the wait for each tier; no fix before that. |
| [K423](k/K423.md) | FIXED | no | D164 | pack on arrival or pace small creates to the packer; the ENOSPC case shown on a mount; conditions per figure. |
| [K425](k/K425.md) | FIXED | no | D164 | a reproducer (umount, then mount at once, in a loop) and the fix, either in efs_stop_start or by umount waiting for the exit. |
| [K429](k/K429.md) | OPEN | no | D164 | bounded, paced retry with a cell counting retries per second under a permanent admit failure (red-before on base). |
| [K435](k/K435.md) | OPEN | no | Fable, Dec 21 | seal files counted after many mounts, then removed under a proof that no late PUT of the session can arrive. |
| [K281](k/K281.md) | OPEN | no | D164, sorted Dec 23 | A stale fragment copy that passes the member's record check hides a good copy in another root |
| [K380](k/K380.md) | OPEN | no | D164, sorted Dec 23 | after a lost or damaged reclaim journal, a member leaves dead fragments of inodes whose metadata group it does not host (space of deleted files never returns) |
| [K381](k/K381.md) | OPEN | no | D164, sorted Dec 23 | a member without the coordinator group discards the refused stage abort hint; writes meeting a stranded publication stage wait until the recovery pass (fsync() EIO possible) |
| [K386](k/K386.md) | OPEN | no | D164, sorted Dec 23 | one write(), fsync() or close() in test_k122_same_chunk multi8 takes 10.9 to 13.4 s against its 8 s bound on devel |
| [K396](k/K396.md) | OPEN | no | D164, sorted Dec 23 | write(), fsync() or close() can return EIO although data of the file was acknowledged, or its own wait was granted, less than 30 s before: the no-progress clock of a call is not reset by progress it depends on |
| [K408](k/K408.md) | OPEN | no | D164, sorted Dec 23 | 24 timed waits build their deadline from CLOCK_REALTIME, so a wall-clock step shortens or lengthens them |
| [K409](k/K409.md) | OPEN | no | D164, sorted Dec 23 | with marks pending for a member that stays down, the rebuild scan reaches a returned member's marks only after up to M/1,024 seconds |
| [K413](k/K413.md) | OPEN | no | D164, sorted Dec 23 | write() or fsync() returns ENOSPC after three placements were refused as full, while an untried member still has room |
| [K421](k/K421.md) | OPEN | no | D164, sorted Dec 23 | the client follows a NOT_PRIMARY hint with no pause, so two members naming each other loop at network speed |

## Verification owed

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K005](k/K005.md) | VERIFY | no | D164 | Cell owed: the fence script enumerates every session-owned mutating entry point, each refusing an UNREGISTERED or FENCED epoch on a mount. Hardware-RDMA k05 groups; a candidate run. |
| [K012](k/K012.md) | VERIFY | no | D164 | The historical trigger, still unisolated; and the candidate run. All four combinations are run (wave 1002 cells and the netem arm; see Dispositions). |
| [K015](k/K015.md) | FIXED | no | D164 | Run lost-reply mode on distinct hosts, a cold-remount read and the historical W52 A/B. See K110 for kill modes. |
| [K020](k/K020.md) | VERIFY | no | D164 | Real-host capacity and protection-debt acceptance: a lane 2 cell on distinct hosts, 3 to 8 members: status and df equal the 3-of-N bound; a full member creates no silent debt. |
| [K048](k/K048.md) | VERIFY | no | D164 | Cell owed (near the top of its lane): tests/test_w130_dir_fault.py with individually fsynced names and a live cross-group migration, exact set compared. W130 storm gate; K74 ORCD listing. |
| [K062](k/K062.md) | VERIFIED | yes | D164 | Run the wider live authority matrix deferred in wave 1158 (D164). |
| [K075](k/K075.md) | VERIFY | no | D164 | a mounted cell linking a confirmed cross-group route to a correct readdir() and stat() (lane 1); tests/test_dir_migrate_route.py covers the hop bound and no replan. |
| [K106](k/K106.md) | VERIFIED | yes | D164 | Exercise interrupted lock waits on a healthy mounted cluster, the D164 follow-up beyond the Alpha 1.0 gate. |
| [K109](k/K109.md) | VERIFY | no | D164 | The S2 method gate with clean unmounts during the stall at production caps; distinct hosts (the fix ran on xorinox with three private members on loopback). |
| [K113](k/K113.md) | VERIFY | no | D164 | 512 MiB snapshot window, distinct hosts, RDMA; whether a member converges while the leader moves to newer images (a late ack for an older one is dropped); FAIL: K119. |
| [K122](k/K122.md) | VERIFY | no | D164 | Check sticky g_wb.err and refusal visibility in a mounted test and identify the multi8 writer wait. Carries an Alpha 1.0 release-note line. |
| [K130](k/K130.md) | VERIFIED | no | D164 | Mounted cell owed (reachability unproven): a leader change during the first REPORT pull. The first REPORT of a rewrite should carry the right base (fsync 5.3 ms against 2.0 ms). |
| [K170](k/K170.md) | VERIFY | no | D164 | Truncate ENOMEM site not located at d86d58e98: the cell first locates it or drops the claim. Candidate run, ior shape. At the deadline write() EAGAIN, fsync()/close() EIO. NUL bytes: K191. |
| [K217](k/K217.md) | VERIFY | no | D164 | the give-up is hook-forced (real stuck flush not provoked); a given-up multi-chunk set and a revoked delegation (K236) need own cases. K201: failed bytes below size. |
| [K220](k/K220.md) | VERIFY | no | D164 | 4 KiB by 8 processes: non-root 0.942 of uid 0, the held-mode read takes `idx_mu` per write(); decide after K224 changes that lock. A mount by real root. Limit: a root remount removing nosuid. |
| [K224](k/K224.md) | VERIFIED | no | D164 | Verified Dec 23 on two sanitizer series with controls (wave 1859) |
| [K234](k/K234.md) | VERIFIED | yes | K-row Owed / review #3649 | VERIFIED for the 1.0 check. In 1.2, add the slow and loss cases from `scripts/evidence/k234/throttle.sh` to `test-long`. |
| [K261](k/K261.md) | FIXED | no | D123 and D95 Dec 13 amendment | Run the candidate. Coverage gaps include a leader change or member stop with a batch in flight, non-admitted tickets under load, and more than four members on one host. |
| [K273](k/K273.md) | VERIFY | no | D164 | a counter at the append flush's room-wait deadline, shown to print, then the load cell on a larger host under the K329 40-fdatasync load. RDMA, direct I/O, sanitized client. |
| [K291](k/K291.md) | FIXED | no | D157 | Run group K291 on a frozen candidate. Measure stop latency during reclaim journal replay and verify clean shutdown during a pending join and after admission. |
| [K293](k/K293.md) | VERIFIED | yes | K-row Owed / review #3649 | VERIFIED for the 1.0 check. In 1.2, test `rmdir` on a just-renamed directory, cross-directory renames and aborted renames. |
| [K300](k/K300.md) | OPEN | no | D164 | Run group OR on the candidate and record the remaining Intel1 TCP host-capacity limit. |
| [K341](k/K341.md) | VERIFY | no | D164 | A leader pass that holds the host mutex 400 ms or more still times out its reads; decided by the K342 rerun with K367 and K369. |
| [K347](k/K347.md) | OPEN | no | D164 | The K342 rerun on the K369 head decides the three stage=put failures; the s11 append-lock kind is fixed (wave 606). Then s17b and content. |
| [K349](k/K349.md) | OPEN | no | D164 | Check the focused case on the K342 fix head and document the remaining single-NVMe load limit. The repetition series gates beta under D168. |
| [K367](k/K367.md) | VERIFY | no | D164 | Qualify the fixed head with a focused natural-election cell that checks errno. The repetition series gates beta under D168. |
| [K369](k/K369.md) | VERIFY | no | D164 | the K342 rerun with K367; merged-head lists, storms and `make asan-check` are done. |
| [K372](k/K372.md) | VERIFIED | yes | K-row Owed / review #3649 | VERIFIED for the 1.0 check. In 1.2, check the receive deadline for a silent member and whether a leader change ends the wait. Cover the remaining L44 create outcome alongside K106 and K205. |
| [K378](k/K378.md) | OPEN | no | D164 | A deterministic near-quota red cell: the spare is placed elsewhere on four members, visible debt on three; a design note for b and c, then code on fable's order. Part a is on devel. |
| [K383](k/K383.md) | VERIFIED | no | K-row Owed / review #3649 | VERIFIED for the 1.0 check. In 1.2, observe live `efs-mgmt status` during the mounted four- and six-member restarts with K379. |
| [K393](k/K393.md) | OPEN | no | D164 | Which deadline (constant, value, where set); for a sample of the 2,025 single-attempt cases, how long the third member took to answer that PUT and where. No deadline is raised as a fix. |
| [K397](k/K397.md) | OPEN | no | D164 | K395's cause (this row's EIO); the retry figures for the title's minutes; the overshoot past 30 s goes to K417. |
| [K399](k/K399.md) | VERIFY | no | D164 | the mounted face (no hook yet) and the effect on K367 after. |
| [K426](k/K426.md) | FIXED | no | D164 | rerun test_b6_room_claimant alone in a loop on one host to get the rate; trace which claim succeeded and whether the bytes fit. |
| [K427](k/K427.md) | FIXED | no | D164 | the path K89's fix does not cover, or a regression; per-call samples, and leader placement held the same between TCP and RDMA. |

## Limits documented in 1.0 and follow-up

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K388](k/K388.md) | OPEN | no | D157 (D154–D156) | Close APPEND-4A and P.1/P.2 together, including option B ordering and the two-mount mounted cases. |
| [K356](k/K356.md) ENOSPC part | OPEN | no | D141 | Count journaled reclaim as progress during a space wait and prioritize unlinked files over maintenance. Verify that a write after unlink on a full filesystem avoids premature `ENOSPC` (L43). |
| [K389](k/K389.md) | OPEN | no | D164 (supersedes D128) | Design to fable (what is pinned, who releases it, what a resumed member does with a held REPORT, wire change or not); the red-before test; the fix; the P sentence without the exception. |
| [K402](k/K402.md) | OPEN | no | D157 (D133, D150) | Qualify automatic fencing for silent sessions and ensure blocked calls resolve within D64. |
| [K422](k/K422.md) | OPEN | no | D166 item 3, then named remainder | Close remaining small-file zero-payload waste after the 1.1 all-zero fragment change, using the row’s size cases. |
| [K424](k/K424.md) | OPEN | no | D166 item 7, then named remainder | Trace extra GETCHUNKS and GETATTR and rerun separate-file reads after the 1.1 reader work. |

## Already verified

| Row | State | Blocks alpha | Release basis | Evidence |
|---|---|---|---|---|
| [K274](k/K274.md) | VERIFIED | no | D123 and D95 Dec 13 amendment (Kind still says 1.1) | Candidate 3 and wave 1194 mounted evidence. The row records gate exclusions and links [K284](k/K284.md). |

## Regression coverage

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K031](k/K031.md) | VERIFY | no | Wave 1211 | Gate an RDMA mount that daemonizes and checks stat(), mkdir(), write() and read-back. |
| [K042](k/K042.md) | VERIFIED | no | Wave 1211 | done: unit cases in test_session_cleanup_cli.py and the mounted busy cell |
| [K055](k/K055.md) | VERIFIED | no | Wave 1211 | Run the slow-member fsync regression cell over real RDMA. |

## Product

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K136](k/K136.md) | VERIFIED | no | Wave 1211 | done: test_k136_replica_digest.py with four runs at once, test_k136_removed_parent.py red on the control and green on devel; the leak is K454 |
| [K205](k/K205.md) | VERIFY | no | Wave 1211 | Cover blocking write() with one of three members stopped, checking errno and short count. Carries an Alpha 1.0 release-note line. |
| [K329](k/K329.md) | VERIFY | no | Wave 1211 | Find and fix the stat() EIO or EBUSY path beside an open writer under load, then pass the mounted regression. Carries an Alpha 1.0 release-note line. |
| [K431](k/K431.md) | FIXED | no | K-row Owed (D164) | Reproduce fencing with unstored writes followed by stop --force-discard, then fix the teardown stall. |
| [K432](k/K432.md) | FIXED | no | K-row Owed (D164) | Measure the adjacent working and failing TMPDIR lengths for the stop-control endpoint, then fix mount startup. |

## Test reliability

| Row | State | Blocks alpha | Release basis | Close when |
|---|---|---|---|---|
| [K430](k/K430.md) | FIXED | no | K-row Owed (D164) | Use an operation bound for the timing-sensitive test, with a red-before on a slowed disk and a verdict on the G reference host. |
| [K433](k/K433.md) | FIXED | no | K-row Owed (D164) | Fix G part 1 group selection and fault builds in the test runner after the gate freeze, using the original G part 1 failure as the red-before. Investigate why two-way sanitizer execution gives little speedup. |
| [K434](k/K434.md) | FIXED | no | Fable, Dec 21 | A red run of the tool on a cluster, then read the reply with its real structure. |
| [K436](k/K436.md) | FIXED | no | Fable, Dec 21 | Print the batch time and the frames per batch under names that say so, with a red case first. Needed before any 1.4 transport comparison. |
| [K437](k/K437.md) | FIXED | no | Fable, Dec 21 | Every refused fault in efs-bench prints its BENCH_FAIL line, or the test reads the exit code alone; red case first. |
| [K439](k/K439.md) | OPEN | no | Fable, Dec 22 | write() never returns EBUSY on a regular file: wait for the unit's discard, EIO with a line at the progress bound; on K403's branch |
| [K440](k/K440.md) | FIXED | no | Fable, Dec 22 | unmount does not wait on the open-retry worker's 100 ms sleep: wake on append due or stop |
| [K441](k/K441.md) | CLOSED | no | Fable, Dec 22 | stated limit (P50): NOFLUSH would keep record locks after close(), red 5 of 5 |
| [K442](k/K442.md) | CLOSED | no | Fable, Dec 22 | not a defect: the fixture killed the client mid-unmount; D150/K402 |
| [K443](k/K443.md) | VERIFIED | no | Fable, Dec 22 | mounted run near a full backing file system (K350 case B): f_bavail near 0 when fsync() returns ENOSPC |
| [K444](k/K444.md) | FIXED | no | Fable, Dec 22 | an unmount that waits prints what it waits for when the wait starts and on each change |
| [K446](k/K446.md) | FIXED | no | Fable, Dec 22 | a fenced mount's read() returns EIO, also on a descriptor opened before the fence (D92) |
| [K447](k/K447.md) | FIXED | no | Fable, Dec 22 | role and term change records are never dropped by the telemetry queue |
| [K448](k/K448.md) | CLOSED | no | Fable, Dec 22 | four test-long cells fit their rows on every gate host, or the host's sync floor is in the row text |
| [K449](k/K449.md) | FIXED | no | Fable, Dec 22 | a call meeting a hung but connected member learns within about an election time, not 5 s |
| [K450](k/K450.md) | FIXED | no | User, Dec 22 (D180) | a caller with CAP_FOWNER gets Linux's result from utimensat() and chmod() |
| [K451](k/K451.md) | OPEN | no | User, Dec 22 (D180) | touch of the mount's top directory needs write permission or ownership |
| [K452](k/K452.md) | FIXED | no | Fable, Dec 22 | client.sh stop reaches the mount with no metadata leader |
| [K453](k/K453.md) | FIXED | no | Fable, Dec 22 | a give-up at unmount prints the session uuid and the fence command |
| [K454](k/K454.md) | OPEN | no | Fable, Dec 22 | no row or inode number of a removed directory stays in the metadata store; metadata track |
| [K455](k/K455.md) | FIXED | no | D180; fable, Dec 22 | listing the mount's top directory needs read permission on it |
| [K456](k/K456.md) | OPEN | no | fable, Dec 22 | a snapshot transfer starts again whenever the leader takes a newer image |
| [K457](k/K457.md) | FIXED | no | fable, Dec 22 | a failed look at a store root is taken for absent; a PUT can write a second copy |
| [K458](k/K458.md) | FIXED | no | coordinator, Dec 22 | stat() can show the old mode for 50 ms after another mount's chmod(); red on devel |
| [K459](k/K459.md) | FIXED | no | fable, Dec 22 | fsync() keeps returning EIO on a growing file after its kept bytes were stored; red cells kept, below-read |
| [K460](k/K460.md) | OPEN | no | fable, Dec 22 | a mount keeps up to 62 connections per member; bounded by use, idle ones returned (1.1) |
| [K461](k/K461.md) | OPEN | no | fable, Dec 22 | a new leader may prepare full images again and again and send none; red unit owed |
| [K462](k/K462.md) | OPEN | no | fable, Dec 22 | new small files of one directory use one of 4 or 7 of 14 drives per member (1.1) |
| [K463](k/K463.md) | OPEN | no | fable, Dec 22 | a bound for the metadata block cache of the whole store; alpha 1.5 (D192), measurement first |
| [K464](k/K464.md) | OPEN | no | fable, Dec 22 | The unmount total also counts the chunks fsync() marks; red unit first. |
| [K465](k/K465.md) | FIXED | no | fable, Dec 22 | A name lookup answered BUSY ends by time without progress, not after 16 tries; red unit first. |
| [K466](k/K466.md) | OPEN | unstated | fable, Dec 22 | RELEASE ends with EIO on slow drives; first show whether bytes are missing, by a read-back of known bytes. |
| [K467](k/K467.md) | OPEN | no | fable, Dec 22 | A mode and owner change in one request is stored as two; make it one entry on the member. |
| [K468](k/K468.md) | FIXED | no | fable, Dec 22 | A member is silent while it flushes a received image; move the flush to the import thread. |
| [K469](k/K469.md) | OPEN | no | fable, Dec 22 | A snapshot image has no checksum over its rows; a checksum per chunk, checked before install. |
| [K470](k/K470.md) | FIXED | no | fable, Dec 22 | open(O_CREAT|O_EXCL) creates the file, then returns EBUSY without a log line when a later step gets no answer. |
| [K471](k/K471.md) | FIXED | no | fable, Dec 22 | Two packer jobs write backoff_until_ns without an atomic; the pause after a failed copy can be cut short. |
| [K472](k/K472.md) | OPEN | no | fable, Dec 22 | stat() or open() waiting for another mount returns EINTR on an ordinary signal; Linux file systems do not. |
| [K473](k/K473.md) | FIXED | yes | fable, Dec 22 | read() beside a repeated overwrite of the same bytes can return EIO; the file is whole. |
| [K474](k/K474.md) | OPEN | yes | fable, Dec 22 | 33 small separate write() calls into one chunk after a failed read of it can store zeros over its other bytes. |
| [K475](k/K475.md) | OPEN | yes | fable, Dec 22 | A member whose drive hangs is not reported anywhere; redundancy is lost without a word. |
| [K476](k/K476.md) | OPEN | no | fable, Dec 22 | A read finds a damaged fragment and nobody repairs or reports it. |
| [K477](k/K477.md) | OPEN | no | fable, Dec 22 | Small unsaved changes are never written out by time; Linux does it after about 30 s (D188). |
| [K478](k/K478.md) | OPEN | no | fable, Dec 22 | Four calls return EBUSY where Linux returns EIO after a flush without progress. |
| [K479](k/K479.md) | OPEN | no | fable, Dec 22 | One mark per chunk: a second damaged copy is counted as good by fsync(). |
| [K480](k/K480.md) | OPEN | no | fable, Dec 22 | The limit of 4,096 connections per member can't be set, and nobody is told when it is near. |
| [K481](k/K481.md) | OPEN | no | fable, Dec 22 | fsync() on a full store waits 30 s and mostly returns EIO instead of ENOSPC. |
| [K482](k/K482.md) | FIXED | yes | fable, Dec 22 | After ftruncate(), a read() of a part just written again can return zeros until it is published. |
| [K483](k/K483.md) | OPEN | no | fable, Dec 22 | A mount told to stop while calls run prints nothing until they end. |
| [K484](k/K484.md) | FIXED | no | fable, Dec 22 | A new mount fails at once while the members are at their connection limit, perhaps with wrong advice. |
| [K485](k/K485.md) | FIXED | yes | fable, Dec 22 | A read() can return the bytes from before a write() that had already returned on this mount. |
| [K486](k/K486.md) | OPEN | no | fable, Dec 22 | After one copy is found missing on a member, its other copies are not checked until an unclean restart. |
| [K487](k/K487.md) | OPEN | no | fable, Dec 22 | With all members at their connection limit, metadata leadership moves on hundreds of times in minutes. |
| [K488](k/K488.md) | OPEN | no | fable, Dec 22 | One stat() in about nine runs takes 14 to 15 s while a member is frozen, against at most 7 s. |
| [K489](k/K489.md) | OPEN | no | fable, Dec 22 | With uploads refused while buffer room comes and goes, write(), fsync() and close() end only after 81 to 270 s. |
| [K490](k/K490.md) | OPEN | no | fable, Dec 22 | One member down, a copy lost on another in its present run and found by a read: a later fsync() still returns 0. |
| [K491](k/K491.md) | FIXED | no | fable, Dec 23 | After a write that was given up on the same file, a new write() can be dropped in a short gap, and fsync() returns 0. |
| [K492](k/K492.md) | OPEN | no | fable, Dec 22 | Every removed file leaves at least one small record in the metadata store for good. |
| [K493](k/K493.md) | OPEN | no | fable, Dec 22 | data written to the system disk after a drive's mount goes away |
| [K494](k/K494.md) | OPEN | no | fable, Dec 22 | starts with an empty store under its old identity if every storage directory is empty |
| [K495](k/K495.md) | OPEN | no | fable, Dec 22 | no way back for a server whose drive was replaced |
| [K496](k/K496.md) | OPEN | no | fable, Dec 22 | fsync() after a tiny write twice as long since K474's fix |
| [K497](k/K497.md) | FIXED | yes | fable, Dec 22 | fsync() fails while the first server runs empty |
| [K498](k/K498.md) | OPEN | yes | fable, Dec 22 | an emptied first server votes in the old cluster |
| [K499](k/K499.md) | OPEN | no | fable, Dec 22 | rows of cache rights stay after a file is removed |
| [K500](k/K500.md) | OPEN | yes | fable, Dec 22 | base moved before the upload: old read(), and a report on the wrong base |
| [K501](k/K501.md) | FIXED | yes | fable, Dec 22 | a mount stores bytes it already had accepted once more, over another mount's newer write |
| [K502](k/K502.md) | OPEN | no | fable, Dec 22 | new mounts refused while busy mounts hold all connections of a member |
| [K503](k/K503.md) | OPEN | no | fable, Dec 22 | writing a metadata image takes 1 MiB of memory per segment |
| [K504](k/K504.md) | OPEN | no | fable, Dec 22 | an I/O error on a server's first drive makes it refuse every upload |
| [K505](k/K505.md) | OPEN | no | fable, Dec 22 | a read's search over a server's drives grows with their number |
| [K506](k/K506.md) | OPEN | no | fable, Dec 22 | metadata rows on the drive have no checksum |
| [K507](k/K507.md) | OPEN | no | fable, Dec 22 | a damaged metadata block on one member turns a committed change into a refusal there |
| [K508](k/K508.md) | FIXED | no | fable, Dec 22 | zeros in place of old data after a given-up write() |
| [K509](k/K509.md) | OPEN | no | fable, Dec 22 | two bad members and a free one: fsync() returns EIO after about 60 s, the free one is not tried |
| [K510](k/K510.md) | OPEN | no | fable, Dec 22 | truncate(), open(O_TRUNC), fallocate(): EIO after a fixed 8 s though the members answer |
| [K511](k/K511.md) | FIXED | no | fable, Dec 22 | After a failed upload retry a given-up older write leaves no lost mark; EIO once |
| [K512](k/K512.md) | OPEN | no | fable, Dec 22 | An upload ending during a retry that then fails is thrown away; EIO once |
| [K513](k/K513.md) | OPEN | no | fable, Dec 22 | two ThreadSanitizer reports: a stop flag in the server, the member count in the client |
| [K514](k/K514.md) | OPEN | no | fable, Dec 22 | EIO for a write() that a retry would have stored, two mounts on one part |
| [K515](k/K515.md) | OPEN | no | fable, Dec 22 | useless traffic to a member that never answers, up to 78 MB/s |
| [K516](k/K516.md) | OPEN | no | fable, Dec 22 | one slow drive lets 12 mounts fill a member's connections |
| [K517](k/K517.md) | OPEN | no | fable, Dec 22 | many calls return EBUSY where Linux has EIO |
| [K518](k/K518.md) | FIXED | no | fable, Dec 22 | calls fail after 1 s behind one older operation |
| [K519](k/K519.md) | OPEN | no | fable, Dec 22 | a server at its connection limit is listed as DOWN |
| [K520](k/K520.md) | OPEN | no | fable, Dec 22 | the 17th waiting flock() of a mount fails with EAGAIN |
| [K521](k/K521.md) | OPEN | no | fable, Dec 22 | 4 KiB random writes cost the mount 21 times the CPU of sequential ones |
| [K522](k/K522.md) | OPEN | no | fable, Dec 22 | rewinddir() returns names already removed |
| [K523](k/K523.md) | OPEN | no | fable, Dec 23 | a mount refused for its version does not say so |
| [K524](k/K524.md) | OPEN | no | fable, Dec 23 | a restarting member is taken for a full one: two of three copies until the rebuild |
| [K525](k/K525.md) | OPEN | no | fable, Dec 23 | read() EIO in the instant a silent member answers again |
| [K526](k/K526.md) | OPEN | no | fable, Dec 23 | truncate() beyond the largest file size gives EIO, not EFBIG |
| [K527](k/K527.md) | OPEN | no | fable, Dec 23 | rest of K501: older bytes over another mount's newer ones in a narrow window |
| [K528](k/K528.md) | OPEN | no | fable, Dec 23 | an unanswered upload holds its whole ticket stream |
| [K529](k/K529.md) | OPEN | no | fable, Dec 23 | a given-up upload can close its ticket stream until remount |
| [K530](k/K530.md) | OPEN | no | fable, Dec 23 | dead options of the qualify test |
| [K531](k/K531.md) | OPEN | no | fable, Dec 23 | a writer without a pause: the part can no longer be stored, close() EIO |
| [K532](k/K532.md) | OPEN | no | fable, Dec 23 | two locks taken in both orders, by reading |
| [K533](k/K533.md) | OPEN | no | fable, Dec 23 | two pieces of one close() carry the same number, by source |
| [K534](k/K534.md) | OPEN | no | fable, Dec 23 | a telemetry test fails when the reporter pauses; test only |
| [K535](k/K535.md) | OPEN | no | fable, Dec 23 | two starts on one mount point: the refused one can leave a dead mount |
| [K536](k/K536.md) | OPEN | no | fable, Dec 23 | one call can wait several times in a row, up to 103 s |
| [K537](k/K537.md) | OPEN | no | fable, Dec 23 | --stop through a symlink finds no mount; under a second mount on the path it stops the hidden one |
| [K538](k/K538.md) | OPEN | no | fable, Dec 23 | leader marked down while it answers on open connections; EIO after 35 s; members accept no new connection |
| [K539](k/K539.md) | OPEN | no | fable, Dec 23 | fsync() EIO after 30 s with two good copies, third member answers BUSY for good; by source, 1.0 too |
| [K540](k/K540.md) | OPEN | no | fable, Dec 23 | one write() and fsync() sometimes stores a part twice; the extra copy goes within 90 s, bytes right |
| [K541](k/K541.md) | OPEN | no | fable, Dec 23 | fsync() can return EIO before 30 s without progress, after four attempts that fail at once; in 1.0 too |
| [K542](k/K542.md) | OPEN | no | fable, Dec 23 | test_e3_catchup.py and test_w159_apply_wait.py run about twice their budgets, on 1.0 too |
| [K543](k/K543.md) | OPEN | no | fable, Dec 23 | a failed read of one segment's last block: the compaction answers success and deleted entries come back, on 1.0 too |
| [K544](k/K544.md) | OPEN | no | fable, Dec 23 | stale replay: one branch would keep the published bytes instead of the mount's own and answer success; no way to it known |
| [K545](k/K545.md) | OPEN | no | fable, Dec 23 | a member that cannot apply keeps leading: all changes EIO until it is stopped |
| [K546](k/K546.md) | OPEN | no | fable, Dec 23 | a member's own missing row counts as 'file dead' (by source) |
| [K547](k/K547.md) | OPEN | no | fable, Dec 23 | sound members apply a write without a grant (second line of defence) |
| [K548](k/K548.md) | OPEN | no | fable, Dec 23 | resync must replace, not merge; say why the local store was unusable |
| [K549](k/K549.md) | OPEN | no | fable, Dec 23 | a merge of overlapping level 1 segments loses newer values in silence |
| [K550](k/K550.md) | OPEN | no | fable, Dec 23 | full listen backlog: member never marked, request held 30 s |
| [K551](k/K551.md) | OPEN | no | fable, Dec 23 | fsync-split line: report_ms is always 0 |
| [K262](k/K262.md) | OPEN | yes | fable, Dec 23 | A read() beside writes of the same mount returns two versions in some runs; reopened. |
