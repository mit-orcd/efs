# K130: a whole-chunk rewrite after a small write of the same chunk fails fsync with EIO

**Current state (Nov 12, UTC): REPRODUCED on devel `ac2fab04b`, 3 of 3, not diagnosed, no fix.** One mount, one writer, one file, no fault and no second client: `pwrite` of a whole 128 KiB chunk at offset 0 and `fsync` (0), `pwrite` of 4 KiB at offset 0 and `fsync` (0), `pwrite` of the whole chunk again and `fsync`: `EIO` after 1.44 s. Every later `fsync` on the descriptor and the `close` return `EIO` as well. The client log shows the REPORT of the third write refused as stale in every round with nothing replayed (`report-stale: chunks=1 runs=0 committed=0 replayed=0 retained=1`, about 64 rounds in 1.4 s). Found by the independent review of K122 round 4 on a devel copy (xorinox) and on the K122 branch's merge base `60c9fcdad`, so it is at least three waves old; confirmed by the coordinator on nuc. Remaining: the server's refusal reason, the first commit that has it, the fix, a gate test. Row: [K130](../k/K130.md).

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

## Not determined

- The reason the host refuses the third REPORT (the review read it as a refusal that is not the K122 stamp guard: an unconditional whole-chunk record over a chunk that holds a span).
- The first commit that shows it. It is in `60c9fcdad` (wave 84).
- Whether a buffered (non-fsync) writer meets it, and which real workloads do (an in-place rewrite of a small file after a partial update does).
- Whether the file's content is intact afterwards (not read back in these runs).

## Reproduction

1. Build: `make -j8 && make tests/faults/efsd` in a tree on a Linux host with FUSE.
2. Run from the repository root: `TMPDIR=<scratch dir> python3 scripts/evidence/k130/seq.py` ([`seq.py`](../../../scripts/evidence/k130/seq.py), about 20 s). It prints errno and seconds of every call.
3. Expected on devel `ac2fab04b`: step 2 `fsync` errno 5.
4. Cleanup: the script stops its cluster and removes its work directory.
