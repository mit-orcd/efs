# EFS Alpha 1.1–1.4 · Third scope review

**Astra · 21 December 2026 · devel `a889f45da`**

**Revise the Alpha 1.2 checklist before landing it.** The
[roadmap](/Users/mike/git/efs/docs/status/release-roadmap.md) and [1.3 checklist](/Users/mike/git/efs/docs/status/alpha-1.3-checklist.md)
reflect the requested release changes. The [1.2 checklist](/Users/mike/git/efs/docs/status/alpha-1.2-checklist.md)
still misses five follow-ups. Fable’s second read and five placement rulings
remain pending in [thread 678](http://127.0.0.1:8765/ui/board/678).

I compared the working copies with the three SHA-256 values in reply 3639.
All matched. The [saved review](/Users/mike/git/efs/review-20261217/out/scope-review-20261221/README.md)
contains the earlier versions and agreed corrections. Its two status lines agree.
Wave 1243 applied section 3. The submitted drafts now incorporate sections 1 and 2.

## Five Alpha 1.2 follow-ups missing from the checklist

These obligations are separate from the five placements awaiting Fable.
Keep the four VERIFIED results for their original tests. Track the remaining
work as K062 and K106 already do. Adding all five as distinct entries would
bring the draft from 65 to 70 assigned rows before any placement rulings.

| Record and source | Outstanding work |
|---|---|
| [K234](/Users/mike/git/efs/docs/status/k/K234.md) · waves 1211 and 1230 | Move the slow and loss cases from `throttle.sh` into `test-long`. The passing unmount test covered a different condition. |
| [K293](/Users/mike/git/efs/docs/status/k/K293.md) · wave 1238 | Test removing a just-renamed directory, cross-directory renames and aborted renames. |
| [K372](/Users/mike/git/efs/docs/status/k/K372.md) · Owed and wave 1224 | Check the receive deadline when a member goes silent and whether a leader change ends the wait. Track the remaining L44 create-outcome case. Coordinate with K106 and K205. |
| [K383](/Users/mike/git/efs/docs/status/k/K383.md) · wave 1238 | Observe live `efs-mgmt status` during restart. The four- and six-member tests already passed and captured snapshots. |
| [K395](/Users/mike/git/efs/docs/status/k/K395.md) · waves 1164 and 1166 | Identify why the member answers BUSY and for how long. Record the original I/O error and budget before conversion. K397 mentions K395 but only describes the symptom and retry timing. |

## Suggested placements for Fable

| Open tie | Recommendation | Evidence and boundary |
|---|---|---|
| [K278](/Users/mike/git/efs/docs/status/k/K278.md) | **1.1 investigation** | Measure sequential read-map latency under D158. The speculative prototype slowed reads. Keep it unmerged and require fresh mappings after peer mutations. |
| [K291](/Users/mike/git/efs/docs/status/k/K291.md) | **1.2 verification** | The startup-stop fix is on devel. Check frozen-candidate evidence before repeating tests. Journal replay and stops during join or admission remain coverage questions. |
| [K332](/Users/mike/git/efs/docs/status/k/K332.md) | **1.1 regression check with K333** | The K333 fix cut duplicate uploads to about 0.1% in the 16-writer test. Account for the residual before proposing another fix. |
| [K333](/Users/mike/git/efs/docs/status/k/K333.md) | **1.1 regression check with K332** | The buffer admission change landed in `5a80b573c`. Use one 16-writer workload to measure fairness, waits and duplicate uploads. Preserve separate verdicts. |
| [K356](/Users/mike/git/efs/docs/status/k/K356.md) | **Split between 1.1 and 1.2** | Measure reclaim throughput at 4 and 14 stores under 1.1. D141 assigns the full-filesystem ENOSPC fix after unlink to 1.2. Faster cleanup alone cannot prove correct space accounting. |

These are recommendations. The five entries remain outside the assigned counts.
The three [owner questions](/Users/mike/git/efs/docs/status/release-roadmap.md#open-owner-decisions) are separate.

## Remaining wording and test details

- Drop the K015 and K300 cleanup notes at the end of 1.2. Wave 1242 already corrected both records.
- [K433](/Users/mike/git/efs/docs/status/k/K433.md) also records a 1.2 investigation into why two-way sanitizer execution gives little speedup. Link that follow-up separately from the fault-unit runner fix.
- [K350](/Users/mike/git/efs/docs/status/k/K350.md) closed D166 item 9 on the tested hosts. Update the [1.1 storage section](/Users/mike/git/efs/docs/status/alpha-1.1-performance-design.md#storage-engine-and-scale) to retain 4 KiB lengths and identify near-full private-store qualification as the outstanding test.
- Keep D168’s short Hi test in alpha and Hh plus long repetition series in beta. The [1.4 proposal](/Users/mike/git/efs/docs/status/alpha-1.4-metadata-replication.md) now explicitly conditions doorbell batching on measured posting cost. Use the K306 outcome when selecting instrumentation for the appendix.

## Checks

I checked all 89 assigned rows against their State and Blocks alpha fields.
The 65 entries for 1.2 and 24 for 1.3 have unique IDs and no overlap.
All 35 D164 assignments and the ten additions from the prior review are present.
The five open ties are excluded. All 118 draft link occurrences resolved,
including section anchors. The repository documentation check found zero
dangling links and zero orphan scripts. This was a read-only repository review.
No runtime tests, tracker posts, commits or release decisions.
