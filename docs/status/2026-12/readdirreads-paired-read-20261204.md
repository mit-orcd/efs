# readdirreads pieces 1 and 2: readdir of a spread directory waits for two quorum reads in series (Dec 4)

One of the serial waits from the coordinator's Dec 3 review (`server_raft_host_readdir`). Performance work, not an
alpha gate. Piece 1: the wait confirmed by reading, a red count test, the measurement, the table of other serial
reads and a design note. Piece 2 (section 6): the fix built, checked and timed.

**Verdict: pieces 1 and 2: measured and dropped** (the lead's ruling, Dec 4, by the 5 % drop rule).

- **In POSIX terms.** `opendir()` and the first `getdents64()` on a 1,001-name directory spread over both raft groups
  send 4 READDIR RPCs. On devel each RPC blocks for 2 quorum reads one after the other. The fix makes each RPC block
  for 1 paired round instead; names, order, cookies and errors stay the same. On intel2 (piece 1) the second read
  cost 104 µs per RPC, 416 µs of a 3,678 µs listing (11.3 %): that is the upper bound of the saving, reached only if
  the pair cost one read. On xorinox, with the fix built, the waits per RPC fell from 61 µs (30 + 31) to 55 µs:
  6 to 8 µs per RPC, 1 to 4.5 % of a listing, inside the run-to-run spread. The fix does not land: a change in a
  fenced read path of `raft_host.c` does not land for a gain the only measurement cannot show.
- **Observation: the pair costs 1.8 times one read on loopback.** The two rounds barely overlap when both leaders are
  on the mount's member.
- **Why, by reading only (not measured).** Both rounds are started together: `read_proof_read_pair` admits and
  requests both before waiting (`src/server/read_proof.c` 507-549), and the pump starts every requested round in one
  pass (`read_proof_start_requested`, 294-311, called from the pump loop in `raft_host.c`). But each member runs one
  pump thread for both groups, under `h->mu`. That thread sends each group's probe, each follower's pump drains its
  inbox and answers the two groups' probes one after the other, and the leader's pump takes the two replies in series
  (`host_pending_reads`). On loopback a 30 µs round is mostly this pump work (wakeup, drain, reply) and little wire
  time, and the same thread on each member does that work for both groups in turn. Overlapping the rounds then saves
  only the part of a round that is pure waiting.
- **What would revive the piece.** A measurement on a cluster whose three members run on three different hosts, so
  that a round is mostly network time. Use `measure.py` with `readdir-timing.patch` (devel) and
  `readdir-timing-fix.patch` (the fix). The deciding number: the saving per listing, 4 × (first + second wait before
  − pair wait after), must be at least 5 % of the devel listing median. At intel2's listing of 3,678 µs that is
  184 µs per listing, 46 µs per RPC.
- **The fix is kept as evidence, not as source.** `scripts/evidence/readdirreads/readdir-paired-read-fix.patch` is the
  diff of `src/server/raft_host.c` against devel `057029962` (two lines in `server_raft_host_readdir`).
  `scripts/evidence/readdirreads/paired_read_red.py` is the count test; run it against a source tree (red on devel:
  W1, 2 waits; green with the patch, four mutants killed). The fix commits `a142fea8f` (first version) and
  `c8ce5ff86` (the two-line version, its test wiring, budget row and `tests/test_readdir_source_cursor.py` stub)
  exist only in a bundle of the branch `claude/readdir-reads-57db58`, outside Git.
- **Not pursued (piece 3, same reason: each would save one such read).** From the table in section 4:
  `server_raft_host_link`, up to 3 waits for 2 groups (1 repeat); `server_raft_host_rmdir`, up to 3 waits (1 repeat);
  `host_expiry_policy_txn`, 2 waits in series in every pass of its retry loop.

Piece 1 findings, as handed over before the fix:

- **Count:** a READDIR RPC on a directory whose lanes sit in both raft groups waits for 2 quorum reads, one after the
  other. Target: 1. LOCAL directories and HASHED directories with lanes only in the parent's group wait for 1.
- **Cost (intel2, three loopback members):** `os.listdir()` of a 1,001-name spread directory is 4 READDIR RPCs. Each
  waits 104 µs (median) for its second read. That is 416 µs per call, 11.3 % of the call's 3,678 µs median.
  Per RPC the second read is 25 % of the server's time (104 of 419 µs). The drop line is 5 %.
- **Dependency:** on devel the second read's group comes from the directory row read after the first fence. The fix
  plans the pair from an unfenced hint read of the same row, as `host_read_inode_lanes_mask` already does for
  getattr, then rereads the row after the fence (see the design note). The lead allowed this.

**Tested source:** branch `claude/readdir-reads-57db58`, `src/` at devel `c79a587b9` (no `src/` change). Red test:
commit `871482d10`.

**Host:** intel2 (8 cores, gcc 14.4.1, Python 3.12, TCP, buffered I/O, nothing else of mine or others running; load
0.25 to 0.26 before each kept run).

## In POSIX terms

`opendir()` then the first `getdents64()` on an EFS mount: efs-fuse collects the whole directory before it answers
(`efs_fuse_readdir_ino`, `src/client/efs_fuse/getattr.c`). It sends one GETATTR, then READDIR RPCs of at most 256
names (`EFS_READDIR_MAX`) until the server says done. Later `getdents64()` calls on the same descriptor are served
from that buffer and send nothing. So `ls`, `find` and `os.listdir()` of a 1,001-name directory send 4 READDIR RPCs
inside the first `getdents64()`.

For each RPC the member must prove that its replica is current before it reads (K121): one quorum read (ReadIndex) per
raft group the listing touches. A spread directory (HASHED, or SPLITTING on its way there) keeps names in lanes of
both groups, so the RPC needs both groups proven. Devel proves them one after the other: the `getdents64()` blocks
for 2 quorum round trips per 256 names where 1 would do. Nothing else changes: the same names, the same errors.

## 1. The wait on devel, by reading (`src/server/raft_host.c` at `c79a587b9`)

| Line | What | Depends on |
|---|---|---|
| 32694 | `server_raft_host_readdir` | one call = one READDIR RPC = one attempt |
| 32722-32734 | parent's group not hosted here: forward, no read | |
| 32737 | `host_read_index` of the parent inode's group: first wait | the parent ino only |
| 32740 | `host_get_dir_row`: the directory row, after the fence | first read |
| 32743-32760 | a lane group not hosted here: forward | the row's `used_shards` |
| 32766 | `host_read_inode_lanes_reuse` with the parent's group covered: rereads the row, then one `host_read_index` per lane group not yet covered (8523-8566). For a spread directory that is the other group: second wait | the row's `layout` and `used_shards` |
| 32785 | the KV scan, under both fences | both reads |
| 32806-32821 | after the scan, the row again; a lane group the scan did not fence (a split moved names meanwhile) gets one more read and the scan restarts | rare third read |

- **Kinds that take both reads:** layout HASHED or SPLITTING with at least one used lane in the other group. LOCAL
  takes 1 (it has no lanes). HASHED with lanes only in the parent's group takes 1.
- **Does the second depend on the first?** Its group comes from `used_shards` in the row, and the row is read only
  after the first fence. Read literally, yes. But there are only two groups, and an unfenced read of the row before
  any fence names the group to pair; the fenced reread after the pair decides. If the hint was wrong, the existing
  `host_read_inode_lanes_reuse` reads the missing group as today. This is the pattern of `host_read_inode_lanes_mask`
  (8591), already used by getattr and readlink.
- **Does a later page repeat them?** Per RPC, yes: every READDIR RPC, including those with a non-zero cookie
  (`after_src`, `after_name`), reads both groups again. That is K121 (no proof carried across RPCs) and must stay.
  Per syscall, no: a later `getdents64()` on the same descriptor sends no RPC.
- **A related extra read (not counted, not in the fix):** the scan and `host_get_dir_row(..., NULL, ...)` pass
  `host_txn_coord`, which does one more `host_read_index` of the coordinator's group for every unresolved namespace
  intent the scan meets (8185), even if this RPC already fenced that group. It happens only while a create, unlink or
  rename in that directory is between PREPARE and RESOLVE.

## 2. The count test (red on devel)

`scripts/evidence/readdirreads/paired_read_red.py` (first committed as a test under `tests/`) cuts `server_raft_host_readdir`, `host_get_dir_row`,
`host_read_inode_lanes_reuse` and `host_read_inode_lanes_mask` from `raft_host.c` (through `tests/csrc.py`) and
compiles them against stubs. A `host_read_index` stub counts one blocking wait for one group; a
`host_read_index_pair` stub counts one blocking wait for two groups. Evidence only, not in `make test`.

- **W1:** one wait per RPC for each kind: `local`, `hashed-parent-group-only`, `hashed-spread`, `splitting-spread`,
  `hashed-spread-later-page` (cookie 9/`n0512`).
- **F1 (K121):** the transactional row read and the scan assert that every group they touch was fenced in this RPC.
  A second RPC is run and must fence again.
- **F2:** a refusal (NOT_PRIMARY) of either group's read fails the RPC with no names and no scan.

On devel (Mac clang and intel2 gcc 14.4.1): W1 fails for the three spread cases with 2 waits, F1 and F2 hold, exit 1.
Against an uncommitted sketch of the fix (the first read replaced by `host_read_inode_lanes_mask`) it passes with 1.
The stubs model `host_read_index_pair` as one wait. That is true when both groups are led by this member (the
measured case). Where it is not, see the design note.

## 3. The measurement

`scripts/evidence/readdirreads/measure.py`: three loopback members of `tests/faults/efsd` (TCP), one mount on
member 1, both groups' leaders placed on member 1, `EFS_FAULT_DIR_SPREAD_MIN=1000` and `EFS_READ_PROF=1` on every
member. `spread` gets 1,001 names and spreads; `plain` gets 1,000 and stays LOCAL (the threshold is read at each
create apply, so both directories live in one cluster). Five warm-up calls each, then three alternating rounds of 50
timed `os.listdir()` calls per directory. Ports 20200-20299 (`EFS_EVIDENCE_PORTS`). Run 4 adds
`scripts/evidence/readdirreads/readdir-timing.patch` (uncommitted change to `server_raft_host_readdir`: one stderr
line per RPC with the time of each read); its build is a separate tree with only that change.

| Run | Build | `spread` median (rounds) | `plain` median (rounds) | One quorum read |
|---|---|---|---|---|
| 2 | devel | 3,591 µs (4,034 / 3,584 / 3,508) | 2,515 µs (2,561 / 2,475 / 2,532) | `ri_leader` 104 µs avg over 19,725 reads; `sleep_quorum` 100 µs avg |
| 4 | devel + timing patch | 3,678 µs (4,490 / 3,556 / 3,584) | 2,552 µs (2,592 / 2,663 / 2,456) | per READDIR RPC, below |

Run 4, per READDIR RPC (620 RPCs per directory = 4.0 per `os.listdir()`, none refused):

| Directory | Layout seen | First read | Second read | Server time of the RPC |
|---|---|---|---|---|
| `spread` | SPLITTING (1) | 105 µs | 104 µs | 419 µs |
| `plain` | LOCAL (0) | 95 µs | 0 | 204 µs |

- **Decision:** the second read costs 4 × 104 = 416 µs per `os.listdir()`, 11.3 % of 3,678 µs (11.6 % of run 2's
  3,591 µs). Over 5 %: the piece lives. The rule is applied per call; per RPC the share is 25 %.
- The `spread` directory was still SPLITTING during every timed call (the drain had not finished). SPLITTING and
  HASHED take the same two reads; the count test covers both.
- `spread` minus `plain` is about 1,100 µs per call. The second reads are 416 of it; the rest is the scan over the
  lanes and the LOCAL leftovers of a SPLITTING directory.
- Only the both-led case was measured: the mount's member leads both groups. A member that follows one group pays
  a remote round trip for that group's read instead.
- `uptime`: run 2 before 0.26, after 0.97; run 4 before 0.25, after 1.15 (the run itself). Run 1 was discarded: it
  started at load 2.20 left by my trial run. Run 3 was discarded: its summary missed layout 1; run 4 is the same run
  with the summary fixed.
- **Raw output:** `intel2:$HOME/efs-artifacts/readdirreads-20261204/` (`run2/`, `run4-timed/`, the discarded
  `run1-disturbed/` and `superseded/`), `SHA256SUMS` sha256 `545967d88f93f4016a1b7e0a7044410fc5123612432f10a4237f87c35c9250f4`.
  Run 2 used the script before the per-RPC summary was added; its output fields are a subset.

Reproduce, in a tree built with `make all efsd tests/faults/efsd`:
`EFS_EVIDENCE_PORTS=20200-20299 python3 scripts/evidence/readdirreads/measure.py OUTDIR 50 3`. For the per-read
times apply `readdir-timing.patch` first. Cleanup: the script stops its cluster; remove OUTDIR.

## 4. Other handlers in `raft_host.c` that read two or more groups in series within one attempt

Direct calls only (`host_read_index`, `host_read_index_pair`, `host_read_inode_lanes*`), plus `host_txn_coord` where
noted. "Other agent's" means the rules file's out-of-bounds list (`claude/k236-finish`). "Independent" means both
groups are known before the first read (pairable as is); "dependent" means the second group comes from a row read
after the first fence (pairable only with a hint read, as above).

| Function | Lines | Serial reads in one attempt | Kind | Other agent's |
|---|---|---|---|---|
| `host_unlink_impl` then `host_unlink_txn` | 25676, 25697, then 25323, 25337 | unlink in a spread directory (`dg != pg`) or of a multi-link file: parent group, dentry group, then `host_unlink_txn` starts with `covered = 0` and reads both again. 4 waits, 2 of them repeats | dependent, and redundant | no |
| `server_raft_host_link` | 27234, 27236, 27279 | parent group, inode group (independent of the first), then the dentry group if it differs from the parent's, even when the inode read already fenced it. Up to 3 waits for 2 groups | independent, then redundant | no |
| `server_raft_host_rmdir` | 24794, 24816, 24889 or 24891 | parent group, dentry group, then the child's group (24891, checked only against the parent's) or `host_read_inode_lanes` with no mask (24889). Up to 3 waits, one a repeat | dependent, and redundant | no |
| `host_expiry_policy_txn` | 23544, 23545 | both groups, one after the other, in every pass of its retry loop | independent | no |
| `host_expiry_update_txn` | 23411, 23430, 23451, 23454 | inode, policy, binding parent, binding dentry groups; no mask, so the same group can be read 2 to 4 times | dependent, and redundant | no |
| `host_create_ex` | 20465, 20496 | parent group, then the dentry group (from the parent's layout) | dependent | no |
| `server_raft_host_mkdir` | 24148, 24180 | a pair of parent and child groups, then the dentry group when parent and child share a group and the dentry does not | dependent | no |
| `host_dir_migrate` | 23227, 23266 | parent group, then the hashed group (from the migration peek); background split, not a syscall | dependent | no |
| `host_namespace_session_prepare` | 19993, 20054 | the second is a re-read of the same group after UNREGISTERED (K86) | conditional, same group | no |
| `host_pub_pack_inner` | 28935, 29013 | inode group, then the lane group (both known from the record) | independent | caller `server_raft_host_publication` is |
| `server_raft_host_getchunks` | 32568, 32626 | inode group, then each group already read again when a page needs a second pass (`n1 >= 2`) | not analysed further | no |
| `server_raft_host_lookup_path` | 32890, 32951, 32968, 32989 | masked: each group at most once per walk, the second dependent on a hop | dependent | no |
| `server_raft_host_rename_at` | 27727, 27740, 27779, 27783, 27902, 27924 | masked (`covered`): each group at most once before the first PREPARE, so at most 2 serial waits; old and new parent are independent but read in series. The post-commit `host_read_inode_lanes` (28351) follows a proposal and must read again. No group read three times in one attempt | independent (two parents), then dependent | no |
| `host_unlink_txn` (alone) | 25323-25393 | masked, at most once per group | dependent | no |
| `host_lookup_once`, `host_utimens`, `host_truncate_lazy`, `server_raft_host_setattr`, `server_raft_host_submit`, `server_raft_host_publication` | | have two or more reads; not analysed | | yes |

The review's remark that rename "can read one group up to three times" does not hold at `c79a587b9` before the
PREPAREs: link and rmdir do read a group twice in one attempt (rows above).

## 5. Design note (for the lead's go)

**Change, in `server_raft_host_readdir` only.** Replace the first `host_read_index` (32737) with
`host_read_inode_lanes_mask(h, parent, &hint, &covered)`, and make the line before the existing
`host_read_inode_lanes_reuse` (32765) add the parent's group to `covered` instead of setting it. The helper makes an
unfenced read of the row, picks the first used lane group that differs from the parent's and is hosted here, and
calls `host_read_index_pair(parent group, that group)`; then `host_read_inode_lanes_reuse` rereads the row under the
fence and reads any group the pair did not cover. The rest of readdir (row, hosting checks, scan, after-scan check)
is unchanged. The later `host_read_inode_lanes_reuse` call then finds every group covered: no wait, one more KV get
of the row (it could go, but keeping it keeps the diff to two lines). No new helper, no change in `host_read_inode_lanes_mask`, `host_read_inode_lanes_reuse` or any
out-of-bounds function.

**Why every attempt still reads fresh state (K121).** `covered` is a local of the RPC, zero at entry. The pair is
two new ReadIndex admissions taken in this call; nothing is kept across RPCs or reused from an earlier attempt. The
unfenced hint read only chooses which group to ask for; the row that decides the reply and the scan are read after
the fences, as today. A wrong hint costs one extra read, never an unfenced reply. The after-scan check (32806-32821)
stays and still catches a group added by a concurrent split.

**Refusal or leader change on one group.** `read_proof_read_pair` returns the first failing group's error.
`host_read_inode_lanes_mask` treats BUSY and NOT_PRIMARY from the pair as "fall back": it clears `covered` and
`host_read_inode_lanes_reuse` reads each group alone, so the refusal surfaces from the scalar read with that group's
leader hint, as today. The RPC then answers NOT_PRIMARY (the client retries at the hinted leader, or the tail of
readdir forwards to a dual host) or BUSY (the client retries). Other errors return at once. Cost of a refusal: up to
3 waits in that RPC instead of 2. The order is the same as today: the parent's group is read first in the fallback.

**Behaviour to check in the fix piece.**
- A lane group not hosted here: devel forwards from the loop after the row (need `{pg, lg}`). With the helper, the
  reuse step returns NOT_PRIMARY first, so the tail forwards with need `{both}`. The answer to the application is the
  same (the client retries at the dual host); the fix keeps the loop's forward by checking hosting before the reuse
  call, or the page states the change.
- `read_proof_read_pair` overlaps fully only when this member leads both groups (measured) or leads the first. When
  it follows the first and leads the second it still sends the second group's round before the first remote read,
  so the second wait is mostly covered. Both followers: a helper pool of 8; when full it falls back to two scalar
  reads (counted as 2 in a stub of that path).

**Mutants the test must kill.**
1. The fix reverted at 32737 (scalar `host_read_index` again): W1 fails with 2.
2. The pair kept but `covered` overwritten again at 32765: the reuse step rereads the other group, W1 fails with 2.
3. `host_read_inode_lanes_mask` call kept, the fenced reread skipped (row taken from the hint): F1 fails (row read
   before fence).
4. `covered` made `static` (carried across RPCs): F1 fails on the second RPC.

The test gets a fifth stub path for the fix piece: `host_read_index_pair` returning NOT_PRIMARY for one group, to
show the scalar fallback answers NOT_PRIMARY with no scan and at most 3 waits.

## 6. Piece 2: the fix (Dec 4)

**Result: PASS on the count, then dropped on the timing (see the verdict at the top). A READDIR RPC of a spread directory now waits for 1 paired quorum read, not 2.** The
measured saving on xorinox is small: the waits per RPC fall from about 61 µs (30 + 31) to about 55 µs (the pair), 6
to 8 µs per RPC (up to 13 µs in server time), 1 to 4.5 % of a listing. That is under piece 1's 5 % line and inside the run-to-run spread. The pair
costs about 1.8 times one read there, so the two rounds barely overlap when both leaders are on the mount's member.
The lead ruled the count the main evidence; the timing is reported with its spread.

**Tested source:** branch `claude/readdir-reads-57db58`, fix commit `c8ce5ff86` on devel `057029962` (merged at
`7a5b8b623`). devel was not merged again after that.

### 6.1 The change (`server_raft_host_readdir`, two lines)

```c
-    rc = host_read_index(h, efs_raft_shard_group(efs_kv_inode_shard(parent)), &hint);
+    rc = host_read_inode_lanes_mask(h, parent, &hint, &covered);
 ...
-        covered = (uint8_t)(1u << efs_raft_shard_group(efs_kv_inode_shard(parent)));
+        covered |= (uint8_t)(1u << efs_raft_shard_group(efs_kv_inode_shard(parent)));
```

- `host_read_inode_lanes_mask` (raft_host.c 8591-8615, unchanged) reads the row without a fence as a hint only, picks
  the first hosted lane group other than the parent's, and waits for both groups in one `host_read_index_pair`. It
  then calls `host_read_inode_lanes_reuse`, which rereads the row under the fences and reads any group the hint
  missed. The reply is decided only by rows read after the fences (K121: nothing is carried across RPCs).
- Why this helper and not an inline hint read: the K161 audit (`tests/test_k161_retained_create_parent.py`) allows a
  plain row read only inside `host_read_inode_lanes_mask`. My first version (`a142fea8f`) read the hint inline and
  the audit failed ("still reads parent with the plain getter"). The two-line version passes that line.
- `covered |=` keeps the groups the pair proved, so the later `host_read_inode_lanes_reuse` does not read them again.
- No other function changed. Not touched: `host_read_inode_lanes_mask`, `host_read_inode_lanes_reuse`,
  `host_wait_refs` and the out-of-bounds functions.

### 6.2 What `getdents64()` waits for

- **Before:** the first `getdents64()` of a 1,001-name HASHED or SPLITTING directory sends 4 READDIR RPCs. Each RPC
  blocks for 2 quorum round trips one after the other: the parent's group, then the other lane group.
- **After:** each of the 4 RPCs blocks for 1 paired round, with both groups' ReadIndex in flight at once. Same names,
  same order, same cookies, same errors. LOCAL directories and HASHED directories with lanes only in the parent's
  group still take 1 read. Later `getdents64()` calls on the same descriptor still send nothing.
- **Unhosted lane group** (this member does not host the other group): devel waits once, then forwards from the
  loop with need `{parent group, lane group}` = groups `{0, 2}`, count 2. The fix leaves the other group out of the
  pair (`host_hosts`), `host_read_inode_lanes_reuse` refuses it with NOT_PRIMARY, and the tail forwards with
  `host_need_both`: the same set `{0, 2}` and count 2, after the same 1 wait, no scan. Check U1 asserts this.
- **Refusal:** if the pair is refused (NOT_PRIMARY or BUSY), the helper falls back to scalar reads; a refused group
  then gives NOT_PRIMARY to the client, as on devel, with no scan and an empty reply.

### 6.3 The count test (now `scripts/evidence/readdirreads/paired_read_red.py`)

It slices the real `host_read_inode_lanes_mask`, `host_read_inode_lanes_reuse`, `host_get_dir_row` and
`server_raft_host_readdir` from `raft_host.c` and stubs the reads, the scan and the forward.

| Check | Asserts |
|---|---|
| W1 | 1 wait per RPC: local, hashed-parent-group-only, hashed-spread, splitting-spread, hashed-spread-later-page |
| F1 | every row read and the scan run after the fences of the groups they touch; a second RPC fences again |
| F2 | either group refused: NOT_PRIMARY, no scan, count 0, at most 3 waits |
| U1 | unhosted lane group: 1 wait, 1 forward, need `{0, 2}`, count 2, no scan (devel's set and count) |
| H1 | wrong hint, both directions: served from the fenced row, the right groups read, at most 3 waits |
| H2 | the hint names a group that refuses but the fenced row does not need it: served OK |

Mutants (each must die on its named check; the test requires exactly this list):

| Mutant | Killed by |
|---|---|
| scalar-first-read (devel's first line back) | W1 |
| covered-overwritten (`=` instead of `\|=`) | W1 |
| mask-dropped (the helper's proof mask thrown away) | W1 |
| refusal-ignored (the helper's error replaced by OK) | F2 |

On devel's source the test fails W1 with 2 waits. On the fix it passes: Mac (clang), intel2 and xorinox (gcc 14.4.1).

`tests/test_readdir_source_cursor.py` also slices `server_raft_host_readdir`. On the branch only (in the bundle), its
stub for the first read was changed to model
`host_read_inode_lanes_mask` (raft_host.c 8591-8615): one read, `covered` set to the parent's group, BUSY when the
test's `read_fail` is set. The unused `host_read_index` stub was removed (`-Werror`). Exit code 0 on the Mac and on
xorinox.

### 6.4 K161 audit, devel against the fix (not edited)

`python3 tests/test_k161_retained_create_parent.py` on the Mac, against devel `057029962` and against the fix: the
outputs are identical except the checkout path in the traceback. Both print "K161 handlers mkdir, link, rename_at
(new parent), readdir read their parent through host_get_dir_row PASS". Both exit 1 on devel's known red
(`host_append_transaction` and `host_report_append_pack`: 1 plain read each, table says 0).

### 6.5 Timing (xorinox)

xorinox: 16 cores, kernel 6.12, gcc 14.4.1, Python 3.12, three loopback members of `tests/faults/efsd`, TCP,
buffered I/O, mount and both leaders on member 1, ports 20200-20299. `measure.py` with 50 calls per directory per
round, three alternating rounds, before (devel `057029962`) and after (fix) runs interleaved. Load was 3 to 5 from
other work on the host (another session used it during runs 1 and 2).

| Run | `spread` median µs | `plain` median µs | `spread` p10 / p90 | `uptime` 1-min before → after |
|---|---|---|---|---|
| before-1 | 1,126 | 799 | 1,096 / 1,410 | 3.62 → 3.88 |
| after-1 | 1,150 | 842 | 1,063 / 1,602 | 3.88 → 3.98 |
| before-2 | 1,270 | 851 | 1,098 / 1,765 | 3.98 → 4.34 |
| after-2 | 1,172 | 845 | 1,079 / 1,759 | 4.34 → 4.59 |
| before-3 | 1,086 | 791 | 1,064 / 1,652 | 4.31 → 5.08 |
| after-3 | 1,079 | 795 | 1,054 / 1,429 | 5.08 → 4.75 |

Per READDIR RPC, with `readdir-timing.patch` (before) and `readdir-timing-fix.patch` (after); 620 RPCs per directory,
4.0 per `os.listdir()`, none refused:

| Run | Directory (layout) | First wait | Second wait | Server time of the RPC | Listing median |
|---|---|---|---|---|---|
| before-timed | `spread` (SPLITTING) | 30 µs | 31 µs | 117 µs | 1,142 µs |
| after-timed | `spread` (SPLITTING) | 55 µs (pair) | 0 | 114 µs | 1,134 µs |
| before-timed | `plain` (LOCAL) | 30 µs | 0 | 59 µs | 826 µs |
| after-timed | `plain` (LOCAL) | 32 µs | 0 | 62 µs | 826 µs |
| before-hashed | `hashed` (HASHED) | 31 µs | 31 µs | 121 µs | 1,196 µs |
| after-hashed | `hashed` (HASHED) | 54 µs (pair) | 0 | 108 µs | 1,144 µs |

- HASHED: `measure.py ... hashed` fills a third directory first and waits until every member logs the end of its
  split drain (`dir step kind=3`, about 221 s for 1,001 names), then times all three. `uptime` before-hashed 4.48 →
  3.83, after-hashed 3.83 → 3.16.
- On xorinox one quorum read is about 30 µs and the pair about 55 µs (1.8 times one read). The waits per RPC fall
  from 61 to 55 µs (`spread`) and from 62 to 54 µs (`hashed`): 6 to 8 µs per RPC. Server time per RPC agrees:
  117 → 114 µs and 121 → 108 µs. Per listing that is about 12 to 52 µs, 1 to 4.5 % of a listing of about 1,140 µs,
  under the 5 % line and within the spread of the listing medians above.
- intel2 (piece 1): one read was 104 µs. If the pair cost one read there, the saving would be 416 µs per listing; that
  is an upper bound, not measured. With xorinox's ratio of 1.8 it would be about 80 µs per listing (20 µs per RPC).
  The fix was not timed on intel2 (another agent's bench was running there).
- Raw output: `xorinox:$HOME/efs-artifacts/readdirreads-20261204/piece2/` (`y-*` kept runs, `x-*` discarded runs
  whose hashed drain outlasted the old 300 s wait, `budget.txt`, `san-*.txt`, `maketest-commands.rcs`, `known-reds-base-vs-fix.rcs`), `SHA256SUMS` sha256 `7a20c5a5189db3a53197463b374e7ef59ff03e14b81beb44a69eb596ff8b5c1d`.

Reproduce: two trees built with `make all efsd tests/faults/efsd`, one at `057029962` and one at the fix. In each:
`EFS_EVIDENCE_PORTS=20200-20299 python3 scripts/evidence/readdirreads/measure.py OUTDIR 50 3` (add `hashed` as a
fourth argument for the HASHED directory). Apply the matching timing patch for the per-RPC lines. Cleanup: the script
stops its cluster; remove OUTDIR.

### 6.6 Gates

| Where | Command | Result |
|---|---|---|
| xorinox | the count test, eight copies at once, three rounds | 24 copies exit 0, slowest 0.326 s (the budget row existed only on the branch) |
| xorinox | `tests/sanitizer_check.sh tsan`, `EFS_SAN_ONLY=k106_accept_starved` | PASS (1 run, 0 failed) |
| xorinox | tsan list `k48_readdir`, `opendir_authority_errno`, `readdir_source_cursor` | PASS (3 run, 0 failed) |
| xorinox | `tests/sanitizer_check.sh asan`, `EFS_SAN_ONLY=opendir_authority_errno` | PASS (1 run, 0 failed) |
| xorinox | asan list, the same three entries | PASS (3 run, 0 failed) |
| xorinox | instrumentation of those entries | `k48_readdir` runs the sanitized tree's daemons (instrumented in both modes). `opendir_authority_errno` compiles its harness with ASan only under asan (`EFS_TEST_SANITIZE`); under tsan it ran uninstrumented. `readdir_source_cursor` compiles with plain `cc` in both modes: uninstrumented, and it is not in the gate's lists (my own `EFS_SAN_LIST`). the count test was not run under a sanitizer |
| xorinox | `make test` | exit 2: stops at `test_k161_retained_create_parent` (devel's known red) |
| xorinox | every other `make test` command on its own, devel's eight known reds skipped | 787 of 787 exit 0 |
| xorinox | devel's eight known reds, in a devel `057029962` tree and in the fix tree | all 8 exit 1 in both, with the same last line (temp names aside) |
| xorinox | `python3 tests/test_make_test_recipe.py`, `python3 scripts/gen_settings.py --check`, `python3 tests/test_env_inventory.py` | 0, 0, 0 |
| Mac | `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py`, `python3 tests/test_env_inventory.py`, `make docs-check` | 0, 0, 0, 0 |

### 6.7 Not verified

- Only the case where the mount's member leads both groups was timed. A member that follows a group pays a remote
  round trip; the pair overlaps those too, so the saving should be larger there, but it was not measured.
- The fix was not timed on a quiet host; xorinox carried load 3 to 5.
- `host_txn_coord`'s extra read per unresolved intent (section 1) is unchanged.

## Scripts on this page

- `scripts/evidence/readdirreads/paired_read_red.py`: the count test (red on devel, green with the fix patch).
- `scripts/evidence/readdirreads/readdir-paired-read-fix.patch`: the dropped fix (evidence only, never merged).
- `scripts/evidence/readdirreads/measure.py`: the measurement driver.
- `scripts/evidence/readdirreads/readdir-timing.patch`: the per-RPC timing lines on devel (evidence only, never merged).
- `scripts/evidence/readdirreads/readdir-timing-fix.patch`: the same lines on the fix (evidence only, never merged).
