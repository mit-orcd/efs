# Devel documentation review — November 12, 2026

**Source:** devel `01b5591dc`; corrections on `devel-doc-review`.
**Purpose:** short task routes, one home per contract/status, correct operator
instructions, and preserved historical evidence. No product behavior, defect
state, deployment or release acceptance changes.

## Coverage and limits

Inventoried all 1,597 tracked Markdown/HTML/text documentation artifacts
(including 1,467 Markdown files, results, source guides and generated copies).
Scanned relative Markdown links across the whole inventory, not only `docs/`;
checked local HTML resources in the illustrated pages. Read current entry
points and operator/developer guides, reviewed scope and status contradictions,
and checked the changed behavioral claims against the owners below.

This is not line-by-line source proof of every historical statement. Dated
measurements keep their original source and verdict; no cluster, external raw
capture, package repository or external URL was revalidated. Current guides
route readers to the authoritative register rather than replacing those
records with another full status list.

## Corrections

| Problem at the reviewed source | Correction / authority |
| --- | --- |
| README says an unclean store needs formatting to recover | K36 verified recovery exists: `src/server/store.c`, `server_put_sync_recovered`, and `tests/test_k36_recovery.py`. COMMIT stays fenced until verification; W123 and power-loss acceptance remain separate. |
| Operations allows quota refusal to become a degraded acknowledgement | `put_fragments_parallel_run` and its caller `efs_client_put_fragments_parallel` in `src/client/write.c` (the two comments marked B5) refuse that outcome; full-member re-placement or ENOSPC, tested by `tests/test_put_retry_budget.py` ("one full member is never a degraded acknowledgement") and the B5 checks. |
| Release notes say `df` counts only members up | `statfs_refresh_usage` / `efs_fuse_statfs` in `src/client/efs_fuse/namespace.c` retain unreachable members' last figures. |
| Operations recommends migration/downgrade; checkpoint default says 10 ms | No compatibility under AGENTS.md; fresh format requires cluster-specific authorization. `HOST_APPLIED_PERSIST_US` and `host_applied_interval` specify 100 ms, bounded 10–1000 ms. |
| Four-node later protection target leads every getting-started page | State alpha's 2+1 scope first; retain D36 in the normative design. |
| Landing pages repeat waves, old OPEN lists and stale RUNNING claims | Link the K register, acceptance matrix and dated ledger. W123's old runtime is a last-observed checkpoint; implementation exists but is not accepted. W124/W125 no longer appear wholly unstarted. |
| Developer brief forbids necessary caller reading | Start narrow, follow shared contracts when required, count understanding and validation reading honestly. |
| Settings names a deleted inventory test; generated appendix title ends at D36 | Point to `scripts/gen_settings.py --check`; remove the hand-copied register range. |
| Illustrated failure/session links omit the month directory | Correct both targets; no widget or simulation behavior changed. |
| Historical results contain 17 unresolved local links | One W93 link relocated. Sixteen baseline/perf paths have no same-path archive blobs; preserve names and reported results, explicitly mark revalidation INCOMPLETE. |
| Test-host page lists the fcstor pool as usable; its ssh example had lost `BatchMode=yes` in the first pass of this review | Host list per [D51](../status/decisions.md#d51--test-hosts-limited-to-eight-no-fcstor-hosts-for-new-sessions-user-nov-12) (user, Nov 12): eight hosts, no fcstor for new work; `BatchMode=yes` restored on both hops so a missing socket fails instead of prompting. The acceptance matrix says its fcstor rows need a new host plan. |
| Test-host page says `k96_status_slots_live` fails under TSan | K107 is FIXED; sentence removed. |

The missing captures are recorded in
[the original profile summary](../../results/measure/20261007-writer-investigation/final-profile-analysis.md).
No raw evidence was removed or copied. The original documentation is also
available with `git show 01b5591dc:<path>`.

## Second pass (coordinator session, same day)

Each behavioral correction above was re-read against the source at
`01b5591dc`; all hold: verified recovery (K36 row VERIFY), the quota refusal
(`src/client/write.c`, comments marked B5), `df` keeping an unreachable
member's last figures (`statfs_refresh_usage` skips a member it cannot reach),
the 100 ms checkpoint default with bounds 10 to 1,000
(`HOST_APPLIED_PERSIST_US`, `host_applied_interval`), the 7/8 automatic quota
(`include/efs/storage_capacity.h`), `EFS_GC_BACKLOG_IDLE_MS` refused at startup
(`src/common/common.c`), `make check` running three gates, and
`EFS_FUSE_PREFIX` alone driving the fuse3 build (Makefile). One name in this
page was wrong and is corrected (the quota function). Changed in this pass:
the two rows above, the D51 entry, a stop line in the agent brief, the Stage 1
row of the status index (it now says which batch R failure stands), and the
notice that pointed four user pages at this review (removed: the page is linked
from the documentation index). The reworded recovery-cursor paragraph of `architecture.md` matches
`load_applied` in `src/server/raft_host.c` (a valid KV cursor, else the
checkpoint file, the greater of both; a malformed or unreadable cursor is an
error); its sentence about a cursor beyond the recovered log was not re-read.
Not checked: anything under `results/`.

## Validation

Documentation checks run locally on macOS, with no daemon or mount:

```sh
python3 docs/gen-architecture-full.py
make docs-check
python3 tests/test_cli_docs.py
python3 scripts/check_k_register.py
python3 scripts/gen_settings.py --check
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
git diff --check
```

Repository-wide Markdown file-target and illustrated HTML resource scans
supplement `make docs-check`, which does not scan all results or HTML links.
These are navigation checks, not qualification of the historical claims.
Linux product, live cluster, performance and interactive-browser gates are
NOTRUN: this branch changes documentation and generated navigation only.

**Results:** PASS for the documentation gate, CLI surface, K register,
generated settings, whitespace and all 13 graph tests. The final link scan
covered 1,468 tracked Markdown pages (including this review) with no unresolved
file targets; illustrated HTML resources also resolve. The status index fell
from 1,743 to 511 words (490 before the second pass). This measures the page, not task-solving speed.

Graph coverage limits remain: `protocol.h` has a partial-extraction warning,
80 code files yield no symbols, and 1,916 call references are unresolved.
Only 4/13 tested paraphrases reach their owner within ten nodes; the graph
tests report that limitation rather than asserting it passes. None of these
navigation checks is product or performance acceptance.

## User-path review after `69ef9d4cc`

Reviewed `5c7988814` and `69ef9d4cc` before editing. The corrected quota
function and test names exist; D51's host scope and the removal of user-page
review notices stand. One wording correction: SSH BatchMode suppresses
prompts; it does not itself ensure use of an existing control socket. The
socket check and the rule against opening a shared connection remain.

The main path now starts with what EFS does, its pre-alpha limits and a local
quick start. The documentation index routes by user task before developer
work. Audit build IDs and checklist bookkeeping moved from guide introductions
to a short qualification/history section, preserving the evidence links.
The quick start has start/check/mount/write/stop steps; optional mkfs,
profiling and RDMA details stay in their references. Shutdown commands are
chained so a failed client stop cannot automatically stop the servers.
No runtime commands were executed, no acceptance verdict changed, and no
host was contacted. Existing doc/CLI checks and rebuilt-graph tests are the
validation gates; this is not a measured usability or live startup test.

User-path validation: `make docs-check`, `tests/test_cli_docs.py`, all 13
`tests/test_code_graph.py` tests and `git diff --check` PASS. The quick start's
four bash blocks pass `bash -n` (syntax only). The graph retains the extraction
and paraphrase limits recorded above. Word counts: project README 387→301,
docs index 547→290, quick start 621→449; not a measured comprehension result.
