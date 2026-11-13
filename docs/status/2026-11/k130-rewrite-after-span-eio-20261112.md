# K130: a whole-chunk rewrite after a small write of the same chunk fails fsync with EIO

**Current state (Nov 12, UTC): FIXED on branch `claude/task-gb-k130` (not merged), K130 stays OPEN until merged and gated.** Cause: the client kept a whole-chunk image as its owned body after a STALE round without ever comparing the span list it names with the host's. The host refuses an unconditional image while a span newer than the image's `delta_base_seq` is listed (`EFS_PUB_STALE_FOLD_LIST`, `src/meta/meta_apply/publish.c:412`). The client's own 4 KiB span sits in its table with no host seq (`delta_seq` stays the newest seq a GETCHUNKS installed), so the rewrite named `delta_base_n=1 delta_base_seq=0` and was refused in every round; the retained record was resent unchanged. A span written by another mount does the same (the retention ran before the pull). Fix (`src/client/write.c`): an unconditional image goes through the pull like every other record, and `stale_retry_owned` keeps it only while the pulled list (count and newest seq) is the one the record names; otherwise it replays under the fresh view. First bad commit: merge `8bded1a42` (Oct 29, wave 38, `agent/h-k38-publication`); `7249fc81e` inside it added the pre-pull retention. Gate `tests/test_k130_rewrite_after_span.py`: FAIL on devel `48edba31a`, PASS 5 of 5 on the fixed tree. **Merge (wave 89, Nov 12):** merged into devel after an independent review (amd, devel `48edba31a` against the branch): no blocking finding; [K130](../k/K130.md) is FIXED. Two corrections from the review are in the section "Merge-time review, wave 89" below: the first bad commit is `4556abd9b`, not `7249fc81e`, and the `buffered` gate case does not reach the defect.

- Purpose: record the reproduction of a defect found beside the K122 review; gate item: none yet (no test in the gate covers this order).
- Verdict: FAIL on devel (the invariant "an application write must not get EIO on a healthy cluster" is broken by a three-write sequence).
- Tested source: devel `ac2fab04b` (`git archive`, no `.git`).
- Build: `make -j8` and `make tests/faults/efsd` on nuc, rc 0; the daemons are `tests/faults/efsd` with no fault variable set.
- Environment: nuc, three loopback members started by `tests/k33_daemons.py`, TCP, both Raft groups led by node 3, one `efs-fuse` mount on node 1, 1 GiB quota per member.
- Raw output outside Git: `~maik/efs-artifacts/coord-k130-20261112/` on nuc (three plain runs, one run with `EFS_RAFT_DBG=1` and the matching log lines; `SHA256SUMS` sha256 `a1f8bbff51a1640e...`). The review's own driver, logs and mutant patches: `~maik/efs-artifacts/taskGB-review-r4-20261112/` on nuc (copied from the review's scratch directory, with its `SHA256SUMS`).

## Result

| Step | Call | Result (three runs) |
| --- | --- | --- |
| 0 | `pwrite` 131072 bytes at 0, `fsync` | 0, 0.02 to 0.03 s |
| 1 | `pwrite` 4096 bytes at 0, `fsync` | 0, 0.01 s |
| 2 | `pwrite` 131072 bytes at 0, `fsync` | **EIO** after 1.44 to 1.46 s |
| 3 | `pwrite` 4096 bytes at 0, `fsync` | **EIO** after 1.45 s |
| 4 | `pwrite` 131072 bytes at 0, `fsync` | **EIO** after 1.44 to 1.45 s |
| end | `close` | **EIO** |

The review measured the same third `fsync` on three trees: devel 1.6 s, the merge base `60c9fcdad` 1.4 s, the K122 branch 16.0 s (that branch removed the 64-round cap, so the loop runs to the 8 s send bound plus the 8 s resolve allowance: 340 rounds per 8 s window). On devel the member logs carry no line for the refusal at the default log level.

## Not determined (before the fix)

- The reason the host refuses the third REPORT (the review read it as a refusal that is not the K122 stamp guard: an unconditional whole-chunk record over a chunk that holds a span).
- The first commit that shows it. It is in `60c9fcdad` (wave 84).
- Whether a buffered (non-fsync) writer meets it, and which real workloads do (an in-place rewrite of a small file after a partial update does).
- Whether the file's content is intact afterwards (not read back in these runs).

## Merge-time review, wave 89

Independent review on amd, devel `48edba31a` against branch `27e2056d4`, three alternating runs unless noted. Raw: `~maik/efs-artifacts/taskGB-review-k130-20261112/` on amd (`SHA256SUMS` sha256 `a31656cc7ecc...`).

- **Verdict:** merge. `seq.py` and the gate fail on devel (EIO at steps 2 to 4 and at close) and pass 3 of 3 on the branch; 200 in-place cycles (whole chunk, 4 KiB at 0 or at 64 KiB): EIO from the first iteration on devel, 0 errors and exact read-back on the branch (192 and 194 iterations per second).
- **First bad commit, corrected.** `seq.py`, one run each: `d09857da5` good, `b5ef40197` (Oct 27) good, `4556abd9b` bad (step 2 `fsync` EIO after 1.25 s). `4556abd9b` removed the view compare for unconditional records; its child `7249fc81e` only skipped the pull and prevented no failure.
- **Every rewrite over a live span pays one refused round, as before Oct 27.** The host accepts an unconditional image only when its `delta_base_seq` is at least the sequence of every live span; the client never learns its own span's sequence (`src/meta/metadata.c`, the export table), so the first REPORT is refused, then a pull, a fetch of the published chunk, a second whole-chunk PUT, a 2 ms pause and the second REPORT. Measured on 200 fresh chunks: 1.0 refusal and 1.0 replay per rewrite, `fsync` 5.2 to 5.4 ms against 2.0 ms for a plain rewrite; the last good tree `b5ef40197` shows the same (5.4 to 5.5 ms). Owed: the first REPORT carries the right base.
- **Plain rewrites are unchanged:** 0 stale rounds on both trees; 376.2, 399.6, 405.9 ops/s on devel against 377.6, 386.8, 402.6 on the branch (three run sets).
- **K38 workloads:** 24 threads writing 4 KiB records into one shared file for 30 s: 0 errors on both trees (1,488 to 1,654 against 1,521 to 1,702 records per second), content exact; the six K38 tests and `tests/test_stale_recovery.py` pass on both.
- **Gate cases:** `buffered` passes on devel too (it does not reach the defect); five of the six cases fail on devel. All six read back through the second mount.
- **Mutants:** the pre-pull retention restored, the compare removed, the replay removed: each fails `tests/test_stale_recovery.py`; the gate fails with one case for the first and five cases for the other two.
- **Seen on both trees, not this fix (row K38):** two mounts writing 4 KiB into one chunk: 8 to 15 EIO per 20 s; two mounts rewriting the same 16 chunks: 4 to 5 EIO per 10 s.
- **Not checked:** a fault or leader change during the pull, units above 64 chunks.

## Reproduction

1. Build: `make -j8 && make tests/faults/efsd` in a tree on a Linux host with FUSE.
2. Run from the repository root: `TMPDIR=<scratch dir> python3 scripts/evidence/k130/seq.py` ([`seq.py`](../../../scripts/evidence/k130/seq.py), about 20 s). It prints errno and seconds of every call.
3. Expected on devel `ac2fab04b`: step 2 `fsync` errno 5.
4. Cleanup: the script stops its cluster and removes its work directory.

## Cause (Task GB)

Server's reason (temporary `fprintf` in a host copy of `PUB_STALE`, not committed): `DBGSTALE why=6 line=412 ino=4097 ci=0 unc=1 dlen=0 exp=a3f2... cand=fa79... ce=0 dbn=1 dbs=0`, in every round, on all three members. `why=6` is `EFS_PUB_STALE_FOLD_LIST`, the unconditional branch of `publish_inner_as`: `d.len && d.content_epoch >= p->content_epoch && d.seq > p->delta_base_seq` for the span of step 1 (seq 1 against the record's 0). The row it looked at: chunk 0 with one live span (4 KiB at 0). Request: unconditional whole image, `delta_len` 0, `delta_base_n` 1, `delta_base_seq` 0.

Client side: `dcache_put_now_budgeted` reads `ce.ndelta` and `ce.delta_seq` from the export table; `efs_export_add_chunk_delta` adds the client's own span without a seq (by design: stamping obs+1 made later conditional images name a list the host does not have). So an UNCOND image after an own span names n=1, seq=0. `stale_repull_replay` then retained UNCOND records before any pull (`7249fc81e`, "avoid unrelated map reads"), and `stale_retry_owned` ignored the delta view for UNCOND, so the same record was resent each round until the retry bound (about 64 rounds, 1.4 s on devel).

## First bad commit

First-parent bisect of devel with `seq.py` (build, `make tests/faults/efsd`, run; bad = errno 5): `59b0f5b56` (line 500 of the first-parent list) good; `d09857da5` good; merge `8bded1a42` bad, its first parent `d09857da5` good; later merges bad (`d5fee2dd3`, `7f57ba711`, `05360d91d`, `c887132c5`). `8bded1a42` merges `agent/h-k38-publication`; inside it `b7ef01a76` (retain an owned unchanged publication) and `7249fc81e` (retain unconditional ones before the pull). The commit inside the second parent was identified by reading and `git log -S`, not by a second bisect.

## Fix

`src/client/write.c`: (1) the pre-pull retention loop of `stale_repull_replay` is removed; (2) `stale_retry_owned` compares `delta_base_n` and `delta_base_seq` with the pulled entry for every record (the base generation only for conditional ones). Why the client side: the host's rule is deliberate (K38: a span newer than the writer's view may be another writer's and must be merged or superseded knowingly); the client holds the owned body and can replay it under the host's current list, which then supersedes the spans. The cost is one pull per STALE round for an unconditional chunk. No timer, sleep, bound or round count changed.

## Tests

- `tests/test_k130_rewrite_after_span.py` (test-long, `tests/budgets.tsv` row, Makefile line): cases basic, 4 KiB at 8192, two 4 KiB writes, two-chunk rewrite where only chunk 0 holds a span, buffered (one fsync at the end), and a span written by the second mount. Every pwrite/fsync/close returns 0; a read through the second mount equals the last write. Devel `48edba31a`: fails (EIO). Fixed tree: PASS 5 of 5 runs, 5 s each.
- Unit: `tests/test_stale_recovery.py`: an unconditional record stays retained only while the pulled list matches; a host list the record does not name, and the client's own span with an unknown seq, replay; a pull error retains the record and returns the error.
- Mutant: devel's `write.c` (fix reverted) fails the gate; `test_stale_recovery.py` fails with the pre-pull retention restored.

## Verification

Commands and exit codes: see the run table below (nuc, `~/efs-taskGB/v`, tree built from the branch head).

| Command (tree at the branch's code commit `9bf97c12b`) | Host | Exit |
| --- | --- | --- |
| `make -j8`, `make test-bins`, `make test`, `python3 tests/test_make_test_recipe.py` | nuc | 0, 0, 0, 0 |
| `python3 tests/test_k130_rewrite_after_span.py` x5 | nuc | 0 x5 (devel `48edba31a`: EIO) |
| `test_stale_recovery.py`, `test_k38_swept_hint_live.py`, `test_k38_protection_now.py`, `test_k38_shared_chunk_pressure.py` | nuc | 0 x4 |
| `scripts/tests_for.py client/write --run`, `meta/meta_apply --run` | nuc | 0, 0 |
| `tests/sanitizer_check.sh asan` (78 run, 0 failed) / `tsan` | nuc | 0 / 0 |
| `gen_ledger.py --write`, `rebuild-code-graph.sh`, `test_code_graph.py`, `gen-architecture-full.py`, `check_put_lifecycle.py`, `make docs-check` | Mac | 0 x6 |

Raw output: nuc `~/efs-taskGB/ver-*.log` and `bis-results.txt` (bisect log: `7f57ba711 BAD`, `7ff52a96d GOOD`, `05360d91d BAD`, `d5a84bc0d GOOD`, `c887132c5 BAD`, `5bbfd104d GOOD`, `8bded1a42 BAD`, `d09857da5 GOOD`). Not verified: a second bisect inside `agent/h-k38-publication`; the fix costs one pull per STALE round for an unconditional chunk (not measured).
