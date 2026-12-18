# EFS alpha 1.0: rows that block (Dec 18, devel 5f831f115)

**OPEN blocking, by proposal: FIX 6 (2 already merged on devel, owe VERIFY: K399, K414), SESSION 11, LIMIT 5, PARK 0 (22 rows).**
**VERIFY blocking: 45 rows collapse into 7 gate runs (plus K393, which needs analysis, not a run).**

Sources: docs/status/alpha-1.0-2plus1-checklist.md (K register), docs/status/k/Knnn.md, docs/status/decisions.md, git on devel.
Read-only; no host touched, no test run. "(inferred)" marks what I concluded rather than read.

## Re-derivation

- Checklist register: OPEN+yes = 22 rows, identical to the given list (K126 K213 K300 K342 K347 K349 K372 K374 K376 K377 K378 K382 K387
  K389 K395 K397 K398 K399 K403 K412 K414 K417). VERIFY+yes = 45 rows. No difference.
- State lag: two OPEN rows already have their fix in devel: K399 (merge 342c05cfa of f3aaaafa0, "user yes, Dec 18"; its page still says
  "Owed: the user's merge yes") and K414 ("fix merged b2aec3e56", D153). Their next step is moving the row to VERIFY, not code.
  K389's merge (c561cf024 of 9ad6eca25) touched only src/raft/raft.c and raft_host.c for the EFS_FAULTS route-3 hold (commit subjects), not the
  publication abort or REPORT age path the row's cause names, so K389 stays unfixed (my reading of `git log` / `git diff --stat`).
- K397 parts 1 (a52b3c959) and 1b (6d7c9ff3d) landed on Dec 14; the row stays OPEN for part 2 and K395's cause.
- PARK: none proposed. known-errors.md rule 1 ("No reproducer fails on demand") rules out K300 (devel arms red per case), K378 (wave 902
  "REPRODUCES ON DEMAND"); K213's k122 case was taken off the parking list by fable (wave 672, restated wave 899).
- libfuse: 3.18.3 IS the default on devel. Makefile:251 `LIBFUSE_VERSION ?= $(shell cat scripts/deps/libfuse.version)`;
  devel:scripts/deps/libfuse.version = `3.18.3` (commit 0eb864517, Dec 11, "one exact libfuse (3.18.3) everywhere, never the system fuse3");
  decisions.md D116 (user, Dec 11): "One libfuse, 3.18.3, deployed once per host; all testing for alpha 1.0 and later uses it".

---

# Part A: OPEN rows that block

Fields per row: S symptom | D data | R reproduces on devel | C cause | B branches | O owner | N next step | P proposal.
Branch check: `git rev-parse --verify -q refs/heads/<b>`; "gone" = no local ref (most are bundled under /Users/mike/git/efs-bundles/).

## A1. Rows that lose or corrupt acknowledged data (yes or unclear)

### K398 (stand-alone)
- S: by source, if an inode number is ever handed out twice, a descriptor on the old file reads/writes the new file's data with no error (same generation 1).
- D: yes (potential): "a mount left up across a re-format reads another file's bytes with no error" (note); "Nothing seen".
- R: none; "found by reading during K397 part 1b". Newest test evidence Dec 14 (wave 873): fence cells on 32d2ba152+devel, fcstor003, not green.
- C: partly: "create.c writes generation 1 on every create; only the allocator's forward-moving watermark keeps a number from reuse".
- B: claude/k398-fence gone (2a16c03d0 not in devel); codex/alpha-k398-b-w8 gone.
- O: "The by-hand session, after K397 part 1b"; K374 pages name "the K398 and K403 session (local_8f785677)".
- N: (wave 873) "Owed: the stub, the sliced harnesses on the Mac, make -i test on the final merged head with 0 differences"; then the watermark audit.
- P: SESSION: source audit of every watermark writer (snapshot install, rebuild from empty, truncation, re-format) plus fence landing; never LIMIT.

### Group T: file times and the times-fix (K389, K382 here; K374, K376, K377, K412 in A2)
Link: K374/K376/K377/K382 pages: "claude-times-fix-546faae33.bundle (49 commits not in devel): src fixes for K374, K376, K377 and K382";
K389 Kind: "the K382 residual after its commit 2"; K412: "Depends on: claude/times-fix". All four times rows owned by the K398/K403 session (wave 1039).

#### K389
- S: write()/fsync()/close() returned EIO and the mount dropped the bytes; a frozen member holding the REPORT past the id window later makes them appear on read.
- D: yes: "Bytes the mount discarded after an I/O error never appear later" is broken; D128 (user): no such limit in 1.0.
- R: no red-before on devel stated ("Reproducer: Owed"); Dec 18 (wave 1041) merge brought the frozen-REPORT red drivers (scripts/evidence/k389).
- C: yes: "An abort of a publication with no staged unit records no seq on its tickets (pub_stage.c ~786), and a received REPORT has no age check".
- B: claude/k389-hold-outside-lock gone (9ad6eca25 in devel: fault-build hold only); claude/times-fix gone; claude/k389-diag3 gone; claude/codex-tests-train gone;
  claude/k372-k389-design a6632acd2, 2026-12-18 (not in devel).
- O: "The times session (claude/times-fix), after the K382 commits". N: Owed: "Design to fable (what is pinned, who releases it ...); the red-before test; the fix".
- P: SESSION: design (pin route, D128) and wire question still open; data reappears, so never LIMIT.

#### K382
- S: owner mount clock 20-30 s ahead dies mid-publication; another mount's write()/fsync() waits on recovery and can exhaust 30 s and return EIO.
- D: yes per note: "makes fsync()/close()/write() return EIO and discards accepted bytes, on 3 members too" (fable).
- R: Dec 18 (wave 1013) red on claude/cells-strict 23b937349, nuc, skewed_stage.py, 3 runs: open() 29.6 s vs 3.9-4.4 s, no errno (EIO form not reproduced).
- C: yes: "The recovery age test takes a stage's age from the publication id's time, the publishing mount's wall clock".
- B: claude/cells-strict gone; times-fix only as bundle claude-times-fix-546faae33.bundle (claims protocol 26, "cannot land as is").
- O: wave 1039: "the K398 and K403 session (local_8f785677) takes this row after its K398/K403 step 4 and second reading".
- N: "starts from claude-times-fix-546faae33.bundle but needs a red on current devel first"; Owed: second-apply cells, commits 1-4, ASan, test_compare.
- P: SESSION: four commits in a protocol-numbered times change; data-discarding so never LIMIT.

### Group L: leaderless members, BUSY answers and where clients retry (K342, K347 here; K395, K397, K417 in A2)
Link: K347 "Not the report path ([K342])", owner "the K342 session"; K395 BUSY candidate "host_stamp_lanes ... (6b0fb84a8, K342)" and "search K168,
K342 and K347"; K397 Owed "K395's cause (this row's EIO); ... the overshoot past 30 s goes to K417"; K417 reproducer "K397's episode 3". K421 (OPEN, blocks no) in K395.

#### K342
- S: fsync() returns -1 EIO after ~35 s (7 mounts, one saturated NVMe, TCP loopback); member held the retried REPORT 32.5 s, answered BUSY after the client gave up.
- D: unclear: "Nothing wrong stayed stored that the run could see; the file's publication outcome was left unknown to the client".
- R: Dec 14 intel1 diag arms (not plain devel) d7f030a65 / e024288a1, 36 runs each: fsync() EIO 16 vs 21 (read Dec 17, wave 913). Plain devel: 0 in 12 (Dec 11).
- C: no: "Not located".
- B: claude/k342-rerun-diag, claude/k393-k342-diag, claude/k342-loop-arm, claude/k342-stamps, claude/k342-lane-batch, claude/k342-lanewait-stamp,
  claude/k342-plain-harness, claude/k367-stamps, claude/k367-gstamps: all gone (bundles, wave 1037).
- O: "The coordinator; unassigned". N: wave 1037 only records bundles; Owed: "no REPORT held past the batched-wait bound (about 4 s) ... Then 36 runs".
- P: SESSION: cause not located; row says EIO on a healthy cluster "cannot be parked".

#### K347
- S: fsync() returns -1 EIO when the data flush ends BUSY (rc -13) at the client's own 30 s no-progress bound; the records publish 32-39 s later.
- D: unclear: "the state of the bytes unknown, in 4 of 55 runs"; "the content has not been read back".
- R: Dec 13: 4 of 55 runs; devel + K342 counter on intel1 TCP: 1 of 24. Not tried since Dec 13 (newest entry wave 656).
- C: partly: "The client's own 30 s no-progress bound ended the flush with stage=put rc=-13"; ticket wait renews only on older-ticket retire (put_ticket_owner.c 361-375).
- B: claude/k347-file-progress gone (fix 59701eea1 in devel per K342 page); claude/k342-eio-cause gone.
- O: "The coordinator; the K342 session". N: (wave 656) ticket wait follows the holder REPORT's progress on any shard; cells plain and TSan; K342 rerun decides stage=put.
- P: SESSION: fix shape stated for one gap, but the three stage=put failures are unexplained and ride on K342.

## A2. Rows with no acknowledged-data loss

### Group L (continued)

#### K395
- S: fsync() returns -1 EIO after 31-36 s while member 3 answers the same REPORT OK in 2-10 ms; client retries hintless BUSY from member 2 26-27 times.
- D: no: calls return EIO or stall; no wrong bytes stated.
- R: Dec 18 (wave 1096) diag/k420-phase episodes 1-3 on fcstor006, all red; reproducer tests/test_k397_fsync_budget.py sixfsync "red in every episode on Dec 18".
- C: partly: dual loop keeps the target on REPORT BUSY and starts at the lowest-id voter; member 2's BUSY site "not yet printed" (candidate host_stamp_lanes).
- B: claude/k395-6162 d9ec0708a 2026-12-18; diag/k420-phase f0132c165 2026-12-18; diag/k420-before a5a33a388 2026-12-18; claude/k395-noleader-reply gone; claude/k397-watch gone.
- O: "the K329 split session". N: "prints at host_stamp_lanes' BUSY ... and at the LOOKUP BUSY source, then one episode, then fable rules".
- P: SESSION: BUSY source not yet printed; outcome is a member hint or a client retry rule.

#### K397
- S: starved accept queues, member 1 restarted: fsync() blocked for minutes (260 s, 290 s; ~26 min by source); part 1/1b (Dec 14) cut it to ~30-37 s EIO.
- D: no: the call blocks; no data effect stated.
- R: minutes form last seen before part 1 (Dec 14: "no stuck fsync() in 16 copies (before: 7 of 32 past 260 s)"); Dec 18 k395a1 fcstor006: fsync() 30.8 s EIO.
- C: yes: "efs_client_put_admit retries the ADMIT up to 50 times, each after a 31 s no-progress end"; member 1 asks only starved members for the leader.
- B: claude/k397-watch-window, claude/k397-watch-red, claude/k397-part1b, claude/k397-report-route, claude/k397-watch, diag/k397-3p, -exit, -terms,
  claude/codex-tests-train: all gone; codex/astra-alpha-integration 4103c2893 2026-12-17 (not in devel).
- O: "The by-hand session". N: wave 1097 watch fix merged (9d589c1d8); Owed "K395's cause ... the retry figures ... overshoot goes to K417".
- P: SESSION: part 2 (remember the hosting member, every reader of g_fwd_leader) waits on K395's cause.

#### K417
- S: a stat()/open()/fsync() that cannot complete returns EIO late: stat() 56.3-59.9 s (tier i), 37.6-38.3 s; fsync() 33.5-36.7 s (tier ii), vs 30 s budget.
- D: no: "Nothing is written wrong: the caller gets EIO, later than its bound".
- R: K397 episode 3, xefs1, devel dcf100f2b: fsync() 33.5 and 36.7 s; K329 plain build stat() 56.3/59.9 s (dates not stated per sighting; row opened wave 1045).
- C: partly: caller map (wave 1078) names candidates (view-path stat up to 15 attempts; 60 s commit deadline; 8 s resolve window); "Not resolved from source alone".
- B: diag/k417-overshoot gone; plain/k417-hook gone (bundled, wave 1084).
- O: "the K329 split session (local_b1032b7e)". N: "the caller map naming the wait for each tier; no fix before that".
- P: SESSION: tier (i) is a defect "whatever bound is chosen"; tier (ii) needs the user's per-call bound.

### Group S: seven mounts on one host (K300, K349; K378 rides the K342 rerun; K378 is not in the times family despite its number)
Link: K349 "metadata commit path shared with [K342]" and "Related: [K300]"; K349 opened as "a different symptom from [K342]";
K378 Owed "The K342 rerun's member-log counts ... no separate series".

#### K300
- S: one of seven RDMA mounts: dir_many_files not done in 75 s, names_crazy_dirs not done in 30 s; "No call returned an error and no wrong data".
- D: no: quoted above.
- R: Dec 14 (wave 705): K342 rerun arms on devel 39e654122 "still time out per case" (36 of 36 runs with leaders split); OR group 1 of 4 reruns (candidate 3).
- C: partly: "with one member leading both metadata groups (K256 ...) ... fixed by K256's change"; wave 705 reopened it.
- B: claude/k300-gap-diag, claude/k342-loop-arm, claude/k387-proof1-diag, claude/k393-k342-diag: all gone; diag head failed its gate (wave 913).
- O: "Unassigned". N: (wave 913) diag head 0a793250e "FAILS and is not landable"; Owed: "The candidate run of the OR group"; intel1 TCP a host-capacity statement.
- P: LIMIT: the same host-capacity sentence as K349 for one-host TCP; only if candidate 4's OR group (RDMA) is green (inferred). Not PARK: devel arms red.

#### K349
- S: seven-mount suite on intel1 TCP misses deadlines (dir_many_files 75 s in 7 of 12, names_crazy_dirs 30 s in 3, query check in 4); "No mount returns an errno".
- D: no: "Nothing wrong was seen stored".
- R: Dec 12, devel 63d351999 + K342 stamps, `scripts/evidence/k300/one_member.sh 12`, intel1 TCP: 10 of 12 red. Not tried since Dec 12.
- C: no: "Not determined".
- B: none named. O: "The coordinator; unassigned".
- N: "The same series on the K342 fix head. Still red there: a statement to the user about three members on one NVMe at load 12-17 on 8 CPUs".
- P: LIMIT: "Three members and seven mounts sharing one NVMe on an 8-CPU host at load 12-17 is not a supported shape; directory-heavy calls may take over 75 s,
  with no errors" (sentence inferred from the row's Owed line).

#### K378
- S: after a degraded write() ack, rebuild PUTs fail; chunk has no spare for 4-33 s (rebuilt 35-93 s after ack); "None was lost and no client logged a read error".
- D: no: redundancy window only; one fsync() EIO overlapping, "a common cause is plausible, not shown".
- R: Dec 17: K358 70 runs, 115 failures after listen; K378 series 204,860 attempts, 0 after listen, 60 before; Dec 14 stock devel d493893f7: 4 in 30 runs.
- C: no: "Not determined: what answers a rebuild PUT with a failure after about 800 ms"; "Neither series settles the original K256 run 6 cause".
- B: none named. O: "The coordinator; the K342 rerun session (member-log counts)".
- N: (Dec 17) "Keep K378 OPEN"; Owed: "The K342 rerun's member-log counts ... no separate series (fable)".
- P: SESSION: reproduces (wave 902; 115 after-listen failures in K358's 70 runs) and cause unknown; not data-losing (all repaired).

### Group T (continued): file times

#### K374
- S: mount A writes 64 KiB/1 MiB, keeps it open; when mount B first stat()s/read()s, st_mtime on A and B moves to B's look time (+1 s or +60 s), with no write.
- D: no: "The data and size are correct".
- R: Dec 13, devel 5cf6f7df4, scripts/evidence/p-pub/partial_chunk_visibility.py on xefs2, one run per case. Not tried since Dec 13.
- C: partly: "Not determined. The probe reads it as st_mtime stamped at publication, not at write()".
- B: claude/partial-chunk-visibility gone; times fix only as claude-times-fix-546faae33.bundle.
- O / N: wave 1039: the K398/K403 session "after its K398/K403 step 4"; "needs a red on current devel first; a row with no red today is re-ruled, not fixed".
- P: SESSION: ~300 lines, format and protocol bump (wave 624), protocol number collides with K388/K398.

#### K376
- S: truncate()/ftruncate()/open(O_TRUNC) store the client's clock as st_mtime; with the client N s ahead, write()s in the next N s leave st_mtime unchanged.
- D: no: times only. R: never run: "from source ... not run".
- C: yes: client sends CLOCK_REALTIME (ops.c:2031), member uses it (raft_host.c:27567), keeps the maximum (append.c:465).
- B: none named (times bundle). O / N: as K374 (wave 1039); Owed: "send 0 so the member stamps its own clock; red-before with a faked process clock".
- P: FIX: cause with lines, fix shape stated (send 0, two mask bits); lands inside the times change.

#### K377
- S: utimensat() to 2030 returns 0; a later write() leaves stat() showing 2030 (POSIX and Linux/XFS: current time).
- D: no: times only. R: never run: "from source".
- C: yes: "the row's time and the lane's are combined by maximum (attr.c)".
- B: none named. O / N: as K374 (wave 1039); Owed: where the max rule came from, then "in K374's fix, with the XFS comparison script".
- P: SESSION: needs explicit_at in the inode row (128 to 136 bytes, wave 624), a format change.

#### K412
- S: ftruncate(fd, current size) returns 0 and a later stat() shows old st_mtime and st_ctime (Linux/xfs advances both).
- D: no: times only.
- R: Dec 18 (wave 1097), devel df095fda8, fcstor005, tests/test_k280_same_size_truncate.py --times: 3 of 3.
- C: yes: K280's fix answers a same-size ftruncate() locally with no SETATTR; truncate_same_size_own (efs_fuse/namespace.c) returns early.
- B: claude/k280 gone (merged 7a3c9702a); claude/times-fix gone. O: "K280 session (red); the fix after claude/times-fix lands".
- N: "a barrier-free time-only record published with the next REPORT on times-fix's age mechanism ... after times-fix lands".
- P: FIX or LIMIT, the user's choice: a deviation from POSIX Issue 7/8 (ftruncate() and truncate() mark both times on success, no size condition) and from Linux on xfs; corrected wave 1102, the earlier "POSIX-conformant" wording was wrong. Fix size on K412.

### Group D: a failed directory operation applied later (D152 class)
Link: K126 Owners "The K372+K389 session after K372's fix (D152 class)"; K372 Owed "K126's unlink as the second caller after".

#### K126
- S: unlink(f) returns -1 EBUSY at 38 s; an append through f is acknowledged; the held unlink is applied later: f gone, data under g (nlink 2 case).
- D: no: "No byte is lost"; the name disappears after an acknowledged write through it.
- R: Dec 18 (wave 1097), devel df095fda8, fcstor005, tests/test_k121_dirop.py unlink-link: 3 of 3, RESULT A.
- C: yes: "host_victim_check (src/server/raft_host.c, now line 26237) returns OK" for an unchanged link count > 1 without comparing revision or size.
- B: claude/cells-strict gone. O: "The K372+K389 session after K372's fix (D152 class)".
- N: Owed: "The guard for any nlink; unlink waits for a definite outcome (D152) instead of EBUSY at 38 s; rename, link, rmdir, mkdir checked".
- P: FIX: guard located with line numbers; same shape as the nlink 1 path.

#### K372
- S: open(O_CREAT|O_EXCL) returns -1 EBUSY after 30 s and the file appears later; a retry gets EEXIST.
- D: no: wrong errno and a create that "fails" then appears.
- R: Dec 18 (wave 1024), devel a0851392f, efs2, same driver: "red in both arms: EBUSY at 30.002 s and the name present 0.2 s after release" (count not stated).
- C: partly: "Not traced" (summary); the fix runs the abandon exchange after the 30 s wait and returns EIO.
- B: claude/k372-fix 07a40454f 2026-12-18 (not in devel); codex/astra-alpha-integration 4103c2893 2026-12-17; claude/k372-red, claude/val-d gone.
- O: "The KV session after K369 lands, with K371"; wave 1040 "the K372 session (local_38070bfa)".
- N: (wave 1040) compare Codex 10442669c and 50aeb4d69 with claude/k372-fix; Owed: tsan and make -i test, second reading, user's merge yes.
- P: FIX: fix green on a mount (3 of 3 both arms); owes gates and the merge yes.

### Others

#### K403
- S: after fsync()/close() returns EIO for refused bytes, every later write()/fsync() on that file from that mount returns EIO until remount, even after ftruncate(0).
- D: no: "read() returns the stored bytes (K217's invariant holds)".
- R: Dec 18 (wave 1093), devel 89ab72c70 (also 42ffd598d, 407fb7f55), aefs2, K403 'kept' cell: EIO every second for 45 s and at 120 s.
- C: yes: give-up adds an 'unresolved' record no drop resolves when the kept set is empty; second record on the in-flight path (write.c:12116).
- B: claude/k403-latch-2 e349b9e5c 2026-12-18 (not in devel); claude/k403-latch gone (bundled).
- O: "the by-hand session". N: build to fable's invariant: "every record add has exactly one resolve"; "No timer ends the error".
- P: FIX: cause and fix shape stated (end as write.c:4260 does), fix branch exists.

#### K387
- S: past members' connection cap, working mounts get fsync() EIO (15 in run 1) and writes stored 2 of 3; new mounts fail in 0.1 s.
- D: no (inferred): bytes stored two of three, no loss stated; redundancy reduced.
- R: devel 903dccfdd, xefs1, EFS_SERVER_MAX_CONNS=128, one run per arm (opened Dec 13, wave 678). Not tried on devel since (inferred from page).
- C: no: "a refused dial read as the member being dead, or a redial storm ...; which dial marked the member down is owed".
- B: claude/val-c12 3a562d27e 2026-12-17; codex/astra-alpha-integration 4103c2893 2026-12-17; claude/conn-cap-trace, claude/k387-get-order gone.
- O: wave 1039: the K393 session (local_5200bd3b), "after K393's cause A". N: (wave 1042/1051) resend-or-not for failed=2 is "the user's durability-versus-latency choice"; fable asks if K393 (b) shows this path.
- P: LIMIT: "A cluster supports about 64 writing mounts (4,096 connections per member); beyond that fsync() may return EIO and writes are stored with
  two of three fragments" (sentence inferred from the row's ceiling figures).

#### K399
- S: a leader whose followers cannot reach it stays leader; metadata calls to that group end with EIO after 30 s; mounted sighting: commit frozen 90 s.
- D: no: "Nothing is lost, but the group serves nothing until the leader stops or the link heals".
- R: Dec 18 (wave 1028): test_follower_bound S1 "fails 3 times on devel's raft.c and passes on the fix"; fix merged 342c05cfa (Dec 18).
- C: yes: "efs_raft_tick's leader branch checks only low capacity"; no check-quorum step-down.
- B: claude/k399-check-quorum gone (f3aaaafa0 in devel); claude/k387-m2, codex/alpha-k399-g-w5, claude/codex-tests-train gone.
- O: "The K387 session (claude/k387-m2)". N: Owed: "the mounted face (no hook yet) and the effect on K367 after".
- P: FIX: fix merged on devel; row state lags.

#### K414
- S: one member answers then stalls: background mount exits 1 after 30 s with nothing mounted; -f waits 30 s per attempt (up to ~25 min).
- D: no: start-up only.
- R: red devel 676de6ded, xefs1, tests/test_k414_held_status.py: background exit 1 at 30.29 s; fix merged (b2aec3e56): every arm ends at 35.01-35.09 s.
- C: yes: "the bootstrap loop (main.c:624, 657-660) makes 50 attempts ... with a 30 s receive timeout".
- B: claude/k414-fix gone (66001887a in devel); claude/cells-k001-k120 gone. O: "src/client/efs_fuse/main.c (raft_bootstrap_metadata)".
- N: (wave 1036) "D153 (user): the 35 s line is published for 1.0; no retry option in 1.0, a candidate for 1.2"; Owed "none for the fix".
- P: FIX: fix merged on devel; row state lags.

#### K213
- S: five tests failed once under load with no error to an application; the blocking case: test_k122_same_chunk longest write()+fsync() 1.05 s vs 1.00 s bound.
- D: no: "none of them returned an error or a wrong byte to an application".
- R: Dec 13 (wave 672), devel (commit not stated), fcstor005, test-long room gate: 1.05 s; passed on fcstor004's devel arm the same day.
- C: no: "Not known for any of the five". B: none named. O: "unassigned; the five tests named in the Item".
- N: (wave 899) "test_k122_same_chunk owes a fix or three green runs on the candidate's host; the other four stay parked (D67)".
- P: LIMIT: "one write()+fsync() under eight-job gate load can take slightly over 1 s" (inferred), as D159 did for K386's tail of the same test.

---

# Part B: VERIFY rows that block (45)

Host classes: VM = Linux VM (xefs1-6/efs1-3); BM = bare metal (amd, intel1/2, nuc); ORCD = fcstor003-006 lanes of candidate 4 (RDMA mlx5_2 per the run book);
ORCD-dist = distinct hosts (members fcstor011-013, client on fcstor003-006), TCP and RDMA. "Ride" = can share one run with the other rows of its run id.

| row | gate owed (as the row states, shortened) | host class | run |
| --- | --- | --- | --- |
| K5 | fence cell over every session-owned mutating entry point; "Hardware-RDMA k05 groups; a candidate run" | ORCD, RDMA | R1 |
| K12 | "The historical trigger, still unisolated; and the candidate run" | ORCD | R1 |
| K15 | lost-reply mode on distinct hosts, cold-remount read, historical W52 A/B | ORCD-dist | R2 |
| K18 | fix landed (515659fc0); "the distinct-host RDMA gate and the candidate run remain" | ORCD-dist + ORCD | R2, R1 |
| K20 | "a lane 2 cell on distinct hosts, 3 to 8 members: status and df equal the 3-of-N bound" | ORCD-dist | R2 |
| K21 | "Candidate 4: groups Hc (TCP) and OR with k21-seven-clients over RDMA ... plus the cut-day RDMA serial step" | ORCD RDMA + BM (Hc on amd) | R1 |
| K29 | "Candidate 4: groups OT, OR, SK and SR" (RDMA append and sustained-load, D63) | ORCD, RDMA | R1 |
| K31 | "A gated RDMA mount cell asserting stat(), mkdir() and write() with read-back (lane 2)" | ORCD-dist, RDMA (inferred) | R2 |
| K33 | "One H10 run over RDMA on the candidate 4 cut head, with the RDMA rows' runs (same hosts)" | ORCD, RDMA | R1 |
| K38 | "groups G, SC and Hi in candidate 4 ... then the user's acceptance" | ORCD + BM | R1 |
| K42 | mounted cell: a shard held BUSY through the 20 s budget, exit code and reason checked | VM (inferred) | R3 |
| K44 | "Merged-candidate qualification on candidate 4, with the cold-query cases" | ORCD | R1 |
| K48 | cell tests/test_w130_dir_fault.py with fsynced names and live cross-group migration; "W130 storm gate; K74 ORCD listing" | VM cell + ORCD | R3 |
| K55 | "The slow mode over real RDMA ... (lane 2); the gated run is TCP only" | ORCD-dist, RDMA (inferred) | R2 |
| K62 | live byte check tests/live/bb_overlay_authority.py:102-115 "wired as a gated cell (lane 1)" | VM (inferred) | R3 |
| K75 | "a mounted cell linking a confirmed cross-group route to a correct readdir() and stat() (lane 1)" | VM (inferred) | R3 |
| K106 | cell: blocking flock wait while one member hangs; whether it ends at 30 s and its errno | VM (inferred) | R3 |
| K109 | "The S2 method gate with clean unmounts during the stall at production caps; distinct hosts" | ORCD-dist | R2 |
| K113 | "production snapshot window (512 MiB), distinct hosts and RDMA" | ORCD-dist, RDMA | R2 |
| K122 | sticky g_wb.err case, mounted refusal test, concurrent-writer and pressure throughput; own test red on fcstor006 (wave 775) | VM cell + ORCD | R3 |
| K130 | "Mounted cell owed ...: a leader change during the first REPORT pull" | VM (inferred) | R3 |
| K170 | cell locates the truncate ENOMEM site or drops the claim; "Candidate run, ior shape" | VM cell + ORCD | R3, R1 |
| K183 | "The candidate run" (4 h candidate soak; 12 h soak is after alpha, D68) | ORCD | R1 |
| K198 | "The candidate run" (12 h one-mount run after alpha, D68) | ORCD | R1 |
| K205 | mounted cell: one of three members stopped, a blocking write(), its errno and count | VM (inferred) | R3 |
| K217 | real stuck-flush path not provoked; given-up multi-chunk set and revoked delegation need cases | VM (inferred) | R3 |
| K220 | non-root throughput decision after K224; "A mount by real root"; own_chmod cell green in a candidate group | VM + ORCD | R3, R1 |
| K224 | "Mounted cell owed: a sanitized client from a Linux clang build" | VM (inferred) | R3 |
| K256 | "The candidate run; RDMA figures without other runs on the hosts" | ORCD, RDMA | R1 |
| K273 | counter at the room-wait deadline, then "the load cell on a larger host under the K329 40-fdatasync load. RDMA, direct I/O, sanitized client" | RDMA host (BM/ORCD) | R5 |
| K329 | "(d), (c), (a)+(b) in that order"; "forced sustained-delay cell asserting stat() -1 EIO at or under 35 s" | BM/ORCD (inferred) | R5 |
| K335 | "Candidate 4: group G (test_k335_decided_lock.py)" | ORCD/BM (G on amd lane E) | R1 |
| K338 | "The final candidate's run" (cell NOT_WIRED, merged 515659fc0) | ORCD | R1 |
| K341 | "decided by the K342 rerun with K367 and K369" | BM (intel1, inferred) | R4 |
| K344 | "Candidate 4: groups G, OT (sigkill-8k) and IN (incarnations.py, 3 runs, TCP, 3 members)" | ORCD/BM | R1 |
| K367 | "A qualification run; the K342 session's natural-election series on the fixed head" | BM (intel1, inferred) | R4 |
| K369 | "the K342 rerun with K367" | BM (intel1, inferred) | R4 |
| K379 | source lines first; "then the cell arms with the identity asserts, measured statfs() times on 4 and 6 members" | VM/BM, 4-6 members (inferred) | R6 |
| K383 | "With K379's run: the mounted 4/6-member restart case with packed segments" | VM/BM, 4-6 members (inferred) | R6 |
| K384 | "the candidate gate's test_k171_report_wait line" | ORCD | R1 |
| K392 | "Only the candidate run remains" (K392C PASS, in make test-long) | ORCD | R1 |
| K393 | which deadline (constant, value, where set); sample of the 2,025 single-attempt cases; arm D count | analysis, no gate | none |
| K407 | "red-before per errno on a real store directory on a Linux host ..., green on devel" | VM | R7 |
| K416 | "the candidate gate's test-fault-units line; K389's fault cases" | ORCD (fault build) | R1 |
| K418 | "the candidate run" (fixtures with canned MANIFESTs recreated) | ORCD | R1 |

## Collapsed gate runs (7)

- **R1 candidate 4 run** (ORCD fcstor003-006 lanes A-D, RDMA + TCP, plus amd lane E; one cut head, per candidate-4-runbook-20261213.md):
  K5 K12 K18 K21 K29 K33 K38 K44 K170 K183 K198 K220 K256 K335 K338 K344 K384 K392 K416 K418 (20 rows, K220 included), plus K122's group-G line and K48's K74 ORCD listing.
  The run book says it is "cut after K363, K369, K367, K342 and K345 land" (K342 is still OPEN).
- **R2 distinct-host run** (members fcstor011-013, client fcstor003-006, TCP and RDMA): K15 K18 K20 K31 K55 K109 K113 (7 rows).
- **R3 mounted-cell lane on a Linux VM** (TCP; cells still to be written for most): K42 K48 K62 K75 K106 K122 K130 K170 K205 K217 K220 K224 (12 rows).
  Inferred: each cell must exist and be red-checked first; once they exist, one VM gate can run them together.
- **R4 K342 rerun** (intel1 seven-mount, bare metal): K341 K367 K369 (3 rows; also decides OPEN K342, K347, K349, K378).
- **R5 K329 load class** (larger host, 40-fdatasync load, RDMA): K273 K329 (2 rows).
- **R6 4/6-member restart and statfs cell**: K379 K383 (2 rows).
- **R7 Linux real-store errno red-before**: K407 (1 row; inferred it can ride R3's VM, which would make 6 runs).
- Not a gate run: K393 (deadline owner by source plus a sample of existing cases).

Rows counted in two runs: K18 (R1, R2), K170 (R1, R3), K220 (R1, R3), K122 (R1 line, R3), K48 (R3, ORCD listing).

---

# Coordinator's review (Dec 18)

- Draft by a read-only helper from the rows and git; reviewed by the coordinator. One-word proposals are proposals, not rulings.
- K399 and K414: the fix is merged on devel and the row still says OPEN. Proposed: move both to VERIFY (K399 owes its mounted face; K414 owes nothing for the fix).
- LIMIT candidates for the user as one list: K412 (times on a same-size truncate; POSIX-conformant), K213 (the 1 s bound of test_k122_same_chunk under gate load; the same test as D159),
  K300 and K349 (seven mounts and three members on one 8-CPU host: a host-capacity statement, only if candidate 4's RDMA OR group is green), K387 (the connection ceiling: past about 64 writing mounts,
  fsync() may return EIO and writes are stored two of three; the user decides whether 'stored two of three after EIO' is acceptable as a limit).
- Never LIMIT: K398, K389, K382 (acknowledged bytes wrong, reappearing or discarded), and the unclear K342/K347 (EIO with the publication outcome unknown).
- Which running session could take which SESSION row (no new sessions until running ones finish):
  - K329 split (local_b1032b7e): K395 now; K397 part 2 and K417 follow from K395's cause; K342/K347 share the BUSY family and could follow.
  - K398/K403 (local_8f785677): K403 now; then K398; the times family (K374, K376, K377, K382, K389) was assigned to it on wave 1039, after K398/K403.
  - K372 (local_38070bfa): K372 to merge; then K126 (D152 class, named on both rows).
  - K393 (local_5200bd3b): K387 (assigned wave 1039).
  - Cells lane 1 (local_d70a1141, idle): the R3 mounted cells on a VM.
  - Unowned: K378 (rides the K342 rerun), K349.
