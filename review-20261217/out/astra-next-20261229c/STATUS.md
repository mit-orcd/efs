# EFS measurement status · 29 December 2026

1. [Large directory · K633](step1-large-directory.md) — **1a NOTRUN for layout and remaining entries**. Both snapshots succeeded, but the normal build exposes neither value. **1b–d done**. Each directory slowed as it crossed 65,536 entries. The query cache accounted for 25.0715 of 32.6315 additional pwrite64 calls per create in these samples.
2. [Writes per call · K627, K275 and write rates](step2-writes-per-call.md) — **Done**. All six operations used fewer syncs per call with eight threads. Member 3 led both groups at all 48 pass boundaries.
3. [Rename requests · K275](step3-rename-requests.md) — **Done**. Four kernel LOOKUPs and six RPCs inside FUSE RENAME, unchanged by listing or renaming the same file again.
4. [Store lookups · K391](step4-store-lookups.md) — **Done**. Zero, four and eight checks per piece after restart with one, four and eight stores respectively. Zero in every first-start control.

[Paths, versions, hashes and commands](paths.md) cover all ten cases. Both shared tracker holds were released at 19:14 UTC. All private processes exited, mounts detached and test ports cleared. All run directories remain.
