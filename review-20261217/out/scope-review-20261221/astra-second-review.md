# EFS Alpha 1.1–1.4 scope review · second pass

**Astra · 21 December 2026 · devel `2333cd6d6`**

The release split is coherent. **Revise the checklists before assigning work from them.** I reviewed the [decision register](/Users/mike/git/efs/docs/status/decisions.md), [test plan](/Users/mike/git/efs/docs/testing/test-plan.md), release pages and the three local drafts. I scanned 433 K records for release labels and compared the 81 checklist rows with their source records. All 35 original D164 moves appear in 1.2. All 81 state and blocking fields agree with the K headers. Several closure criteria describe a different release or only part of the outstanding work.

## Correct before scheduling

| Finding | Action |
|---|---|
| [1.3 checklist, line 43](/Users/mike/git/efs/docs/status/alpha-1.3-checklist.md#deferred-performance) still assigns K260 to 1.3. | D169 and [K260](/Users/mike/git/efs/docs/status/k/K260.md) put sequential dirty-cache stalls in 1.1, measurement first. Keep K258 and K259 in 1.3. The [1.1 instructions](/Users/mike/git/efs/docs/status/alpha-1.1-consolidation.md#k257k259-write-publication-blockers) at lines 178–181 still put K258 before K257. Remove that implied dependency. |
| [1.3 checklist, line 57](/Users/mike/git/efs/docs/status/alpha-1.3-checklist.md) groups IOR under K018 and D122. [1.2, line 9](/Users/mike/git/efs/docs/status/alpha-1.2-checklist.md#fix-open) makes 36 runs part of K342 closure. | Under D168, short `Hi` stays in alpha. The 36-rank `Hh` run and long repetition batches gate beta. Keep a focused K342 regression in 1.2. Put its repeated series in beta. Track D48 scaling independently of `Hh`. |
| [1.2 checklist](/Users/mike/git/efs/docs/status/alpha-1.2-checklist.md) misses ten explicit later assignments. | Add the items below. Separate test work, product fixes and verification. Use the release-specific obligation as the status of each task. |
| [1.2, lines 19, 36 and 38](/Users/mike/git/efs/docs/status/alpha-1.2-checklist.md) omit or blur important acceptance cases. | [K403](/Users/mike/git/efs/docs/status/k/K403.md) needs the stuck write-back error fixed, including both failed mounted cases. [K062](/Users/mike/git/efs/docs/status/k/K062.md) owes the broader live authority matrix. [K106](/Users/mike/git/efs/docs/status/k/K106.md) owes interrupted lock waits even on a healthy cluster. The latter two VERIFIED labels describe narrower 1.0 checks. |

### Ten missing Alpha 1.2 assignments

- **Regression coverage** — [K031](/Users/mike/git/efs/docs/status/k/K031.md) daemon startup, [K042](/Users/mike/git/efs/docs/status/k/K042.md) busy shard, [K055](/Users/mike/git/efs/docs/status/k/K055.md) slow RDMA.
- **Product behavior** — [K136](/Users/mike/git/efs/docs/status/k/K136.md) retired metadata cleanup, [K205](/Users/mike/git/efs/docs/status/k/K205.md) writes with a stopped member, [K329](/Users/mike/git/efs/docs/status/k/K329.md) stat errors under load, [K431](/Users/mike/git/efs/docs/status/k/K431.md) forced stop after fencing, [K432](/Users/mike/git/efs/docs/status/k/K432.md) mount diagnostic for a long socket path.
- **Test reliability** — [K430](/Users/mike/git/efs/docs/status/k/K430.md) time-sensitive benchmark assertion and [K433](/Users/mike/git/efs/docs/status/k/K433.md) missing test environment and prerequisites.

These come from wave 1211 and later K records. Separately reconcile [K278](/Users/mike/git/efs/docs/status/k/K278.md), [K291](/Users/mike/git/efs/docs/status/k/K291.md), [K332](/Users/mike/git/efs/docs/status/k/K332.md) and [K333](/Users/mike/git/efs/docs/status/k/K333.md). Their headings still mention 1.2. Check their remaining obligations against D158 before treating them as release gates.

## Editorial cleanup and handoff

- [1.1 consolidation](/Users/mike/git/efs/docs/status/alpha-1.1-consolidation.md) still presents A11-G as proposed for 1.1 and leaves it on the exit checklist. D169 excludes it. Reconsider it in 1.3 only if 1.1 leaves space or write amplification unresolved. Line 513 labels K388 P.2 both 1.2 and 1.1. Keep 1.2 under D157.
- [K422](/Users/mike/git/efs/docs/status/k/K422.md) and [K424](/Users/mike/git/efs/docs/status/k/K424.md) now assign the work to 1.1 with residual issues in 1.2. Update the [performance design](/Users/mike/git/efs/docs/status/alpha-1.1-performance-design.md#defect-review-and-release-boundaries) to reflect that resolution.
- [1.3 observability](/Users/mike/git/efs/docs/status/alpha-1.3-checklist.md#observability-needed-by-alpha-14) now connects K275, K279 and K357 to 1.4. Make K303 IDs work without FUSE. Record whether K306 retains or replaces `EFS_BATCH_OBS` before the [1.4 appendix](/Users/mike/git/efs/docs/status/alpha-1.4-metadata-replication-appendix.md#implementation-and-tests) depends on it. Doorbell batching remains an optional experiment. Generic batching in step 6 does not specify it.
- Add D168 and D169 to the [roadmap](/Users/mike/git/efs/docs/status/release-roadmap.md), then link it from the documentation index. At review time the roadmap and both checklists were untracked.

This was a documentation review. No repository changes, test runs or release decisions.
