# Astra · K notes, part 2

## Files

This status has 27 lines. Table counts include headers. [sentences.tsv](sentences.tsv) has 32 lines for 31 notes, including K302–K308 separately. [changes.tsv](changes.tsv) has 24 for 23 ranked proposals. [measurements.tsv](measurements.tsv) has 12 for 11 open questions. Each plan below has 21 lines. [../results.tsv](../results.tsv) has 74 lines. Only K397 changed. The complete sentence supersedes the earlier truncation caveat. It remains PARTLY because retries share the remaining budget unless progress renews it.

## First five by expected benefit for the work

1. [K271](K271-plan.md) can remove a scheduling delay for blocked writers with one existing queue operation.
2. [K634](K634-plan.md) can spare repeated attribute reads on warm lookups using the existing revision checks.
3. [K422](K422-plan.md) can save a whole zero payload on a newly created fragment while preserving its record and checksum.
4. [K649](K649-plan.md) can remove one sync per publication for a rebuildable hint, subject to recovery checks.
5. [K638](K638-plan.md) targets duplicate inode reads on several common paths but needs extra validation against concurrent changes.

Sizes estimate production lines with the release files free. Gains and run times are estimates. For future measurements use a built tree, private store, mount and temporary roots, and a fresh empty work directory per run. TREE and BINDIR name that tree and its binaries. Run the Python scripts from the tree root with Python 3. Use `scripts/evidence/k185/gate_ports.py` for loopback fixtures. Record errors separately.

## Partial replies in the retained D173 traces

**Enabled.** The grouped run reused the follower build at `21d73e67bedd` (`c935db2167`, `scripts/evidence/d173-batch/README.md` lines 149–168). See `src/server/raft_host.c:11268` and `src/raft/raft.c:2668,2120-2135` at the measured revision.

**Pair phase — 0 below start, 1,196 at or above start and below end.** Each partial resend in [grouped/frames.tsv](/Users/mike/Documents/Codex/2026-12-18/read-the-efs-tracker-check-for/astra102-package5/follower-20261230/grouped/frames.tsv) matched one Z event in `n1.bin` by group, peer, reply time, next index and prior end. Across the full capture, BO_REPLY_PARTIAL counted 2,240 including 498 BO_ACK_OLDER_WINDOW events. The remaining 1,742 split into 3 setup, 543 solo and 1,196 pair.

Among earlier sends ending at the acknowledged index, 952 cases had only earlier starts, 206 only the same start and 38 both possibilities. Test both kinds of overlap. The redundant send repeats the suffix without losing entries. Separate commit `2c71d66d49` on `astra/meta-102` already retains the unacknowledged suffix through the batch end at its original retry age.

## Scope

K238 retains its earlier NOTRUN for the first write. Its source assessment stands. No new NOTRUN. No code changes, tests, new measurements, hosts, clusters, board messages, merges or pushes in part 2.
