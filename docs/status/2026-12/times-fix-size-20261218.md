# times-fix (claude-times-fix-546faae33.bundle): what it closes, what it changes, what landing costs

Read-only research, Dec 18. Branch tip `546faae33`, merge-base with devel `a4d46066a` (Dec 14, wave 728); devel `10379e167`.
Sources: docs/status/k/K374, K376, K377, K382, K412, K280; decisions.md (D157, D158); alpha-1.0-2plus1-checklist.md; the
branch's commits and pages (k374-mtime-source-20261213.md, k382-design-20261213.md as on the branch).
"(inferred)" marks what no row or commit states.

## 1. The rows

D157 sends correctness fixes *deferred* past 1.0 to 1.2; D158 makes 1.1 engine + client speed. None of these five rows is
deferred: all five say "Blocks alpha: yes" in the row and in the checklist table (lines 500-538), so they are 1.0 work.

Per row: **Defect** (syscall, condition, value, POSIX and Linux/XFS, as the row states it); **Blocks 1.0**; **Closed by times-fix**.

**K374**
- Defect: mount A write()s 64 KiB or 1 MiB and keeps the fd open with no fsync(); A's fstat() shows st_mtime = write + 0.001 s;
  after mount B's stat() or read() both show B's look time (write + 1 s, or + 60 s) with no write in between. POSIX: a time
  once returned must not move without another modifying call; Linux/XFS keeps the write()'s time.
- Blocks 1.0: yes (no note line). Fable, wave 597: a value fstat() returned changes with no modification; two mounts and an
  unsynced write, no fault, no load; rsync, make and backups act on it.
- Closed: not completely. By the diff, the code is there: stat() publishes first (e4d1b9af4), write age = member clock minus
  age (cd3c4e046). By the row: a red on current devel is owed first (wave 1039). Open on the branch pages: the full_store_owner
  case (D98) is not written; cost case (d) (lseek(SEEK_END) before each write, head vs devel) is owed;
  test_k374_stat_publish.py is in no make target.

**K376**
- Defect: truncate(), ftruncate(), open(O_TRUNC) and a UTIME_NOW touch store the client's CLOCK_REALTIME; the member keeps the
  max, so with a client N s ahead the write() calls of the next N s leave st_mtime unchanged. POSIX and Linux/XFS set it at
  each write(). From source, never run.
- Blocks 1.0: yes (no note line). Fable, wave 620: it fails the user's bar (POSIX, or as Linux/xfs) with only a client clock ahead.
- Closed: by the diff yes (eb040cbcf: the client sends 0 plus EFS_SETATTR_MTIME_NOW/ATIME_NOW; the member stamps its clock).
  By the row not yet: no red has been run on any devel (branch page at e7ed8da: "the K376 red run" open); wave 1039 needs one.

**K377**
- Defect: utimensat() sets st_mtime to 2030 and returns 0; a later write() leaves st_mtime at 2030 because the member keeps the
  max of stored and new time. POSIX and Linux/XFS set the current time. From source, never run.
- Blocks 1.0: yes (no note line). Fable, wave 620; the max rule has no user decision behind it (wave 624).
- Closed: by the diff yes (9f45af093: explicit_at, inode row 136 bytes; test_k376_k377_times.py has the --dir XFS comparison).
  By the row: a red on current devel is owed; that test is in no make target.

**K382**
- Defect: a mount 20-30 s ahead dies mid-publication; another mount's write() and fsync() on the file wait for recovery, which
  judges the stage too young until the skew passes, so fsync() can use up its 30 s and return EIO. Red Dec 18 (wave 1013,
  skewed_stage.py): open() returned after 29.6 s instead of 3.9-4.4 s, no errno.
- Blocks 1.0: yes. Note: a mount clock 5-30 s behind plus one leader change, or two mounts 30 s apart with no fault, makes
  fsync()/close()/write() return EIO and discard accepted bytes, on 3 members too (fable).
- Closed: by the diff, commits 1-4 as ruled (wave 652) with the second-apply and late-aborted-copy cells. By the row: a red on
  current devel again (wave 1039); "each commit through ASan units and test_compare" was gated on the whole change only
  (inferred from the gate tables). The residual is K389, its own row.

**K412**
- Defect: ftruncate(fd, current size) returns 0 and leaves st_mtime and st_ctime unchanged. POSIX Issue 7 and 8 mark both for
  update on success with no size condition; Linux/xfs advances both (truncate(path, same) advances neither). Red 3 of 3 on
  devel df095fda8.
- Blocks 1.0: yes. Note: a wrong mtime after ftruncate() is what make and rsync look at; split from K280, whose barrier-free
  fix sends no SETATTR.
- Closed: no, by the diff and by the row. truncate_same_size_own (efs_fuse/namespace.c) keeps its early return on the branch
  (8f430e1a7 only makes it count unstored bytes). The row's fix is a time-only record on times-fix's age mechanism, written
  after times-fix lands; tests/test_k280_same_size_truncate.py --times is not on the branch.

## 2. What times-fix changes

49 commits, 130 files, +2460 / -330 (`git diff --stat a4d46066a..546faae33`).

| area | files | + | - |
|---|---|---|---|
| src/ | 31 | 559 | 191 |
| tests/ | 80 | 1530 | 111 |
| docs/ | 8 | 264 | 12 |
| include/, Makefile, scripts/ | 11 | 107 | 16 |

**Wire protocol:** EFS_PROTOCOL_VERSION 25 -> 26 (eb040cbcf; devel is still 25). Changed messages:
- `efs_msg_inode_setattr`: new mask bits EFS_SETATTR_MTIME_NOW (1<<6), EFS_SETATTR_ATIME_NOW (1<<7); the time value is then ignored.
- `efs_ino_size_rec` (REPORT size record): `mtime` + `mtime_nsec` replaced by `age_ns` (u64) + `reserved` (u32) (cd3c4e046);
  a forwarding member adds the time the request spent with it.
- Member-to-member raft DECIDE command: gains `born:8`, the publication's member time (pack_decide in raft_host.c).

**Stored rows / format** (all need fresh clusters; no store-wide format version exists to check, grep found none):
- inode row EFS_META_INO_BYTES 128 -> 136 (`explicit_at`, 9f45af093).
- publication stage: EFS_PUB_STAGE_VERSION 3 -> 4, length 138 -> 154 + fragments (publication seq, write stamp; 3093b6dc5, cd3c4e046).
- publication pin: EFS_PUB_PIN_VERSION 5 -> 6, length 61 -> 69 (member time at 61; a8b882978).
- put ticket value EFS_PUT_TICKET_VAL_LEN 124 -> 132 (aborted publication seq; 3093b6dc5).
- txn decision record / tombstone carry `born` (member time); EFS_TXN_DECISION_LIVE_MAX + 8 (c77d3ad7b).

**Client side:** utimensat UTIME_NOW and truncate send no clock (namespace.c, ops.c); a stat()/fstat()/getattr of a file with
unstored writes publishes first and returns the member's values (ll_run.c, ops.c, inode_rpc.c); a refused stat() publication
keeps the bytes; each dcache range carries its write()'s CLOCK_BOOTTIME and the REPORT sends the newest age (write.c,
inode_rpc.c); a resend keeps its txid. New faults-only client clock skew hook EFS_FAULT_MOUNT_SKEW_S (settings 145 -> 146).

**Member side:** setattr/utimens stamp the member's clock for the NOW bits; write stamp = receipt time minus age; explicit_at rule
(efs_meta_row_mtime, efs_meta_mtime_of); recovery, finisher, decision sweeper and retired-decision floor age a publication by
member time (raft_host.c, txn.c, pub_stage.c); an ABORT marks the ticket with the publication seq and an older copy is refused
at PREPARE; the >30 s substitution of member time for the id's time is removed (30d71f9fc).

### Commit groups that could land separately

Trial cherry-picks onto devel in the scratch clone: A, B, C apply clean; G conflicts in tests/test_client_metadata_authority.py.
Every group except A and G changes wire or stored bytes, so landing them apart means one protocol/format number each (inferred).

| group | commits | what it does |
|---|---|---|
| A. K382 pre-cells (tests only) | 286a92aef, 3b657e63d | second apply of a publication writes nothing (7 kinds); a very late copy of an aborted publication changes nothing. Ruled to be green on devel first. |
| B. K376 | eb040cbcf (+ cases in 6a6e99943) | protocol 26; truncate and UTIME_NOW stamped by the member |
| C. K377 | 9f45af093 | inode row 136 bytes, explicit_at |
| D. K382 commit 1 | a8b882978, 66c191156, 6a2fcb17a | recovery and finisher age a stage by member time (pin/stage format); clock cells |
| E. K382 commit 2 | 3093b6dc5, 3f2b8bfb2, c77d3ad7b, 052331d24, 89a749b6e, e28d78b4b, fdd54de88 | an ABORT records the publication seq; an older copy is refused at PREPARE |
| E. (continued) | fa630b071, 468e611af, c7df905b3, 2d6d1faba, c2e3ac0c3, b096b35b1 | the floor raised and compared on member time; every decision writer passes member time |
| F. K382 commits 3-4 | e8210bbca, 4818a2ae3, 30d71f9fc, 2d6968a53 | sweeper ages by member time; id kept however far off the mount clock; 30 s substitution removed |
| G. K374 stat publishes first | e4d1b9af4, d7ad91426, 1a46c5994, 8f430e1a7, 0418c3127 | option B; no protocol constant changes (checked) |
| H. K374 write age | cd3c4e046, 4e3a7ca0a, c0f107c25 | age_ns on the wire, stage stamp; resend keeps txid |
| I. test wiring | 4834bc18b, 6a6e99943 | test_k382_mount_clock.py in test-long + budget row 55 s; K376/K377 mounted cases and skew hook |
| docs | e3654c1b4, d580b9258, c61d884c2, 469287d24, 37fe99785, 0a97b6cfd, 0fa1cb8af, 12aaf8207, 2dc582502, a10f01992, 68d9e563c, 59e846f73, ec8167de3, cb98a4766, 546faae33 | pages, P35, gate tables |

### Why it "cannot land as is"

All four times rows (wave 1037): "it claims protocol 26, which K388 and K398 also take, so it cannot land as is."
Wave 1039: its protocol number "is assigned in landing order after K388 and K398"; the owner is the K398/K403 session
(local_8f785677), after its step 4, starting from the bundle but needing "a red on current devel first; a row with no red today
is re-ruled, not fixed."

### What is missing

- A red on today's devel for K374, K376, K377, K382 (wave 1039). K376 and K377 have never been run red on any devel.
- Protocol number after K388 and K398; P35 is taken on devel (K356), so the P entry needs a new number.
- K412's own fix (not on the branch); full_store_owner case; cost case (d); a TSan run ("Not run on this head: the TSan list").
- test_k374_stat_publish.py and test_k376_k377_times.py are in no make target, so no gate runs them; budget rows owed.
- Clock differences between members were not tested (one host per gate).

### Tests it adds

New: tests/test_k374_stat_publish.py (334 lines), tests/test_k376_k377_times.py (335, with --dir XFS comparison),
tests/test_k382_mount_clock.py (212, in test-long and k382-mount-clock-check), scripts/evidence/k374/getattr_count.py.
Extended C units: test_pub_stage.c (+362), test_meta_apply.c, test_txn_retire.c (+30), test_k211_pin_claim.c (+31),
test_mtime_barrier.c; about 60 Python harnesses get one-line adjustments (new stat flag, record layout).
Red on today's devel per a row: none of these. Rows name only K382's skewed_stage.py (wave 1013, claude/cells-strict, not on
the branch) and K412's test_k280_same_size_truncate.py --times (3 of 3, df095fda8). The branch pages record older reds:
test_k374_stat_publish.py red on devel 691bf4b95 (Dec 13), K382 commit 1 cells red on devel (Dec 13).

### Rebase distance

1016 commits on devel since the merge-base (116 touch src/ or include/; 50 touch write.c or raft_host.c; devel added +566/-76 to
raft_host.c and +127/-40 to client/write.c). `git merge-tree` and a trial `git rebase` (scratch clone only) both conflict in
4 files, none in src/: include/efs/settings.h (fault hook count, devel 150, branch +1; at 66c191156),
docs/how-it-works/diagnostics.md (2d6968a53), docs/using/alpha-1.0-posix.md (P35 taken; ec8167de3),
tests/test_make_test_recipe.py (6a6e99943). Textually clean src does not mean semantically clean after 1016 commits (inferred).

## 3. Risk

**Threaded paths touched** (src files using pthread/mutex/atomic that the diff changes): client/write.c (+83/-11, new
dcache_mu and g_putid_mu sections), client/inode_rpc.c (+46), client/ops.c (+40/-37), server/raft_host.c (+120/-79),
meta/txn.c (+90/-16), efs_fuse/ll_run.c, efs_fuse/write.c, efs_fuse/writeback.c, efs_fuse/append.c, efs_fuse/namespace.c,
put_ticket_owner.c, server/handler.c. New `__thread` state: efs_client_stat_unstored, efs_client_stat_publishing,
efs_write_born_ns, rpc_tl_ages (client), txn_born[] notes per thread (txn.c, member).

**Publication code: yes.** client/write.c (report_dirty_ino_run, report_pubid_mint, report_claim_sizes, dcache_add_range,
chunk_put_worker), meta_apply/pub_stage.c (stage encode/decode, pub_pin_prepare, txn_resolve; +62), raft_host.c
(host_pub_unit_stage/commit/abort, host_pub_units_publish, host_txn_recover_one/pass, host_txn_decision_sweep, host_fin_one,
server_raft_host_publication). So asan-check is required (memory rule: make -i test skips test_k190_split), and tsan.

**Stored format and old stores:** four stored layouts change (inode row, stage, pin, put ticket) plus decision records.
Old data is refused per record, not at startup: unpack_inode returns EFS_ERR_PROTO for a row shorter than 136 bytes;
the stage decoder refuses a length or version mismatch; the ticket scan refuses a value length other than 132. A client
on protocol 25 is refused at CLIENT_HELLO (exact version match). No store-wide format check was found, so an old store
starts and fails at its first row read (inferred): fail-closed, but late rather than at open.

## 4. A smaller cut for K412 without the protocol change

No: K412's only member-stamped routes are the age record (wire change) or a SETATTR, which brings back K280's barrier and,
without K376's protocol bits, stores the client's clock (K412 Owed: "a client-clock stamp is not a fix").

## 5. Estimate to land on devel (an estimate, session-hours)

| part | hours |
|---|---|
| Rebase onto devel, 4 conflicts, renumber protocol after K388/K398 and the P entry, re-read the 50 commits on write.c/raft_host.c | 2.5 |
| Red-before on today's devel: K374 (test_k374_stat_publish), K376+K377 (test and skew hook cherry-picked onto devel), K382 | 3 |
| Wire the two unwired tests, budget rows from eight copies, gen_settings --check, env inventory, docs counts | 1 |
| make -i test head vs devel with test_compare.py, on one host | 1.5 |
| TSan list (never run on this change) | 1.5 |
| make asan-check (about 14 min run) plus test_k190_split/wave | 1 |
| make docs-check, landing chain | 0.5 |
| Fixing what the gates find (two defects found at the last gate) | 2 |
| **Sum** | **13** |

K412's own fix after it lands is not in the sum (inferred 2 to 4 more hours).
