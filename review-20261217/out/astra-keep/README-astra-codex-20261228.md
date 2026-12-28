# Fable review of local EFS work · 28 December 2026

**Select individual changes for a fresh branch from devel.** Merging this whole branch would mark superseded implementations and a test-only baseline as integrated. Its purpose is to preserve work for review.

The first parent starts at `devel` commit `156e831bb7bdf2d3337ff3c8cca1f2d0e9835943`. All [78 local tips](branches.tsv) are ancestors here. Of these, 56 were already ancestors of the base. Ancestry says nothing about later edits, acceptance or test coverage.

## Review the 12 clean additions first

The 12 merges below add 80 files. Each merge changes only its own listed topic. Inspect a merge with `git diff MERGE^1 MERGE`. Its original branch tip is `MERGE^2`. For the whole set, run

```sh
git diff --stat 156e831bb7bd 583ed92ef9d4
```

| Topic | Merge | Start here |
|---|---|---|
| `astra/discover-load` | `f27d925f0121` | [d8-load.md](../../../docs/status/2026-12/d8-load.md) |
| `astra/e-e0` | `3a2a79c64909` | [astra-e-e0.md](../../../docs/status/2026-12/astra-e-e0.md) |
| `astra/inv-client-cache-replace` | `4e02b636444b` | [inventory-client-cache-replace.md](../../../docs/status/2026-12/inventory-client-cache-replace.md) |
| `astra/inv-client-reply-codes` | `da5187fd920e` | [inventory-client-reply-codes.md](../../../docs/status/2026-12/inventory-client-reply-codes.md) |
| `astra/inv-fragment-header-uses` | `418b9d799ecb` | [inventory-fragment-header-uses.md](../../../docs/status/2026-12/inventory-fragment-header-uses.md) |
| `astra/inv-read-return-values` | `c2857ab33015` | [inventory-read-return-values.md](../../../docs/status/2026-12/inventory-read-return-values.md) |
| `codex/a11-client-1218` | `c23e9276ed15` | [a11-client-20261218.md](../../../results/stage3/a11-client-20261218.md) |
| `codex/a11-csum-1218` | `b04925250223` | [a11-csum-20261218.md](../../../results/stage3/a11-csum-20261218.md) · [a11-csum-options-20261218.md](../../../results/stage3/a11-csum-options-20261218.md) |
| `codex/a11-frag-1218` | `fe69bfe5c65e` | [a11-frag-20261218.md](../../../results/stage3/a11-frag-20261218.md) |
| `codex/a11-mixed-1218` | `24fb93dfa7c2` | [a11-mixed-20261218.md](../../../results/stage3/a11-mixed-20261218.md) |
| `codex/a11-proof-write-1218` | `a068f644285d` | [a11-proof-write-20261218.md](../../../results/stage3/a11-proof-write-20261218.md) |
| `codex/a11-tools-1218` | `583ed92ef9d4` | [a11-tools-20261218.md](../../../results/stage3/a11-tools-20261218.md) |

D8 stopped during the three-member repeat. The simultaneous read and scaling comparison remain NOTRUN. The E0 report describes bring-up, not current health. Review the Alpha 1.1 measurements against their recorded builds before reusing them.

## Compare the 10 conflicting topics separately

Each merge retains the source tip as its second parent. The tree holds its complete patch from its own merge base. This keeps related code, tests and documentation together without combining incompatible versions. [Conflict paths](conflicts.tsv) come from independent three-way merges against the pinned base in a clean Git repository. Local merge drivers may differ.

| Topic | Base → tip | Review note |
|---|---|---|
| [`astra/alpha-1.0-front-page`](topics/astra--alpha-1.0-front-page.patch) | `3a41493591dc` → `58991be8222e` | Earlier public README. Check current release wording. |
| [`astra/alpha-1.0-reader-docs`](topics/astra--alpha-1.0-reader-docs.patch) | `cf81b2bf3bef` → `6192eb0a0a17` | Review together with the front page and newer release notes. |
| [`codex/astra-alpha-integration`](topics/codex--astra-alpha-integration.patch) | `484e8f5fd359` → `4103c2893337` | 443 commits beyond the common base. Use the [231-path comparison](integration.tsv) to narrow the review. |
| [`sol-raft/d173`](topics/sol-raft--d173.patch) | `54bdfd00caf1` → `9bde99eaea28` | Compare with later local descendants in the D184 work, including `6e8a2d1396`. |
| [`sol-raft/d173-before-k378-repair`](topics/sol-raft--d173-before-k378-repair.patch) | `dc193cdf3265` → `80a936d3cebc` | Earlier D173 variant. Check K378 and K436 separately. |
| [`sol-raft/d173-before-k436`](topics/sol-raft--d173-before-k436.patch) | `d88177988c1a` → `a453ab5def50` | Earlier D173 variant. |
| [`sol-raft/d173-before-test-wiring`](topics/sol-raft--d173-before-test-wiring.patch) | `54bdfd00caf1` → `fa3daedc8025` | Earlier D173 variant before test wiring. |
| [`sol-raft/k456`](topics/sol-raft--k456.patch) | `c84e018b8fb3` → `d263e377be6d` | Compare later snapshot reply handling in local descendant `59250c22dd`. |
| [`test-only/sol-raft-762-before-both-never-land`](topics/test-only--sol-raft-762-before-both-never-land.patch) | `e5d4de470b88` → `97bf205e03ec` | **Never land.** Fault fixture for the historical comparison. |
| [`verify/k113b-757-sol-space`](topics/verify--k113b-757-sol-space.patch) | `46c6abdc098a` → `f7b33cf69c29` | Earlier blocked run. Production-window PASS already recorded at `f854f70f89`. |

For any isolated topic, use `git diff BASE TIP -- path` to see the original change and `git diff BASE devel -- path` to check what has since changed. The local descendants cited above are comparison points outside this collection.

In the integration comparison, **identical** means the final file already matches the pinned base. **New** means the path was absent from both the common ancestor and the pinned base. **Direct** means only the old topic changed an existing file. **Diverged** means both sides changed it differently. These labels do not establish that an old implementation still applies.

## Three worktree drafts

These [snapshots](drafts.tsv) capture 12 uncommitted files separately from their branch tips. They have no new test verdict.

- [`astra/discover-k-a`](drafts/astra--discover-k-a.patch) at `5b909410181d` — Group A incomplete report. Safety stop on tracker thread #778, reply #5376.
- [`sol-roadmap/k310-client-counters`](drafts/sol-roadmap--k310-client-counters.patch) at `98ab8e02cc78` — K310 private client counters, six modified files and one header.
- [`verify/sol-raft-762-evidence`](drafts/verify--sol-raft-762-evidence.patch) at `f62b1db5a1ee` — Four K762 evidence scripts with local environment assumptions.

## Verification

All 13 patches reconstructed their exact original trees in a temporary Git index at the listed bases. No EFS builds or tests were run for this collection. The scripts and patches are review material only.
