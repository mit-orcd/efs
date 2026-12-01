# EFS defect-navigation graph

The canonical local graph is `graphify-out/graph.json`. The entire
`graphify-out/` directory is generated and Git-ignored, including graphs, reports,
manifests, validation results, and query/session caches. Never commit or push these
outputs. Keep the builder, configuration, curated links, and tests in Git; rebuild
the graph locally after cloning. It is a directed multigraph:
parallel relationship types are retained. Source hashes and extractor identity
are in `source-manifest.json`; `GRAPH_REPORT.md` records limitations.
`graph.html` is rebuilt as a community overview above 5,000 nodes. This is
navigation for a source review, never a correctness or performance verdict.

## Scope and rebuild

`scope.json` selects tracked first-party C/header/Python/shell source in `src`,
`include`, `tests` and `scripts`, including live oracles and fault models.
Architecture and user docs, the current decision/work-item ledgers and explicitly
listed contracts are indexed. A proposal remains a proposal; a historical status
inside a retained ledger is not promoted to a current verdict. Dated results,
archive/review discussions, generated architecture duplicates and vendored
implementations are excluded. `.graphifyignore` also constrains ordinary scans;
the positive manifest is authoritative for the canonical build.

Install `graphifyy==0.9.97` in a dedicated environment (the build records the exact
extractor module hash; revalidate on upgrades). From the repository root:

```sh
make code-graph-check
python3 scripts/install-code-graph-hooks.py
```

The shell wrapper selects the interpreter from the installed graphify launcher's
shebang. Alternatively run `scripts/build-code-graph.py` directly in the Python
environment that owns graphify. Extraction is local, four workers, zero LLM/API
calls, and refuses missing configured inputs or changed sources during the run.
Stage new source/configuration files before rebuilding: the scan uses tracked
files, not every file present on disk. Do not use generic `graphify update .` as
the canonical builder: it does not recreate EFS's contract/oracle links.

The optional local hook installer preserves existing hooks and their non-graphify
behavior. On the primary checkout it replaces generic graphify rebuilds with this
builder; linked worktrees retain the generic hooks' skip behavior. Other branches
without this configuration retain their original hooks. A hook rebuild refreshes
ignored local outputs after a commit; do not stage or force-add graph snapshots. Hooks are local Git configuration, so each clone
must run the installer. No system/global Git setting is changed.

`--out PATH` builds a review candidate elsewhere; `--validate-only` checks an
existing output. For byte comparisons use `PYTHONHASHSEED=0`, the same extractor
and the same input tree. The source base commit may differ when input bytes do
not; compare the manifest's per-file hashes as well as the base commit.

## How to query

Component known: start with `graphify explain <tag>` (the catalogue tag, the
`scripts/tests_for.py` subsystem). Owner unknown: `graphify query` to locate it,
then `graphify explain` on what it finds. Both come before the first grep or
source read.

Curated question routes (`routes.json`): for a recorded question in its recorded
wording the first NODE line names the owner and the next command; other wordings
mostly miss (5 of 13 paraphrases reached the owner when measured); add a route when you had to search
(see [question-routes-20261111.md](../../docs/status/2026-11/question-routes-20261111.md)).

```sh
graphify explain client/efs_fuse.writeback
graphify query host_apply --seed host_apply --context calls --budget 1500
graphify explain W145-snapshot-unproven-tail
```

The component node names the guide, the contract header, the implementation
and the catalogued tests in one neighbourhood, nothing else.

Component nodes (Task EB) come from the source layout (`src/<dir>/<name>.c`
and `.h` in a directory with a `README.md`, the guide), from the tags and
declared prefixes of `tests/budgets.tsv`, and their `tested_by` edges are what
`scripts/tests_for.py` answers for the tag (Task EF), one edge per test file:
the tag's own rows, children included, are EXTRACTED (`test-catalogue`); a
real component with no row of its own inherits its parent's rows as INFERRED,
labelled `inherited:<parent tag>`; a declared prefix with no rows has none. A
`tested_by` edge is a catalogue route, not measured coverage. The component
guides (`src/**/README.md`) are indexed as documents: headings become sections
and literal symbol mentions link to their one implementation.

`contains`, `calls`, `imports`, `indirect_call` and other AST relationships retain
the extractor's confidence labels. Exact C include paths resolve to selected
headers. Unresolved imports have explicitly labelled boundary nodes: they may be
external or unresolved project-local dependencies. Missing call targets are
reported and omitted, never manufactured as resolved calls.

Markdown headings and literal symbol mentions are indexed deterministically.
`mentions_symbol` is not `calls`, `requires` or a verified behavioral contract.
Ambiguous symbol names are left unlinked. `references_path` from the Makefile is
only a literal path mention, not evidence every platform builds or runs it.

`known-bugs.json` supplies reviewed navigation checks, including the confirmed
receipt, pre-publication durability and index-width defects found with this graph. `documents_finding`,
`affects`, `exercises` and `regression_for` are explicitly curated relationships,
not independently discovered AST calls. Validation also requires actual AST calls
on the W127/W145 production paths and the W125 C oracle-to-implementation edge,
and checks the oracle's distinguishing source literals. Missing/reversed calls,
missing oracle links and changed oracles fail validation. A curated issue label
alone cannot pass these checks. Update a changed case only after reviewing its
new source and test, never merely to make validation green.

## What this does not establish

The extractor is not a C preprocessor, whole-program analyzer or concurrency
checker. Function pointers, embedded generated C/shell, conditional builds and
macros may be incomplete. Parse warnings and unresolved counts are recorded in
the report. It does not infer lock ownership, state writes, barriers, durability
ordering or happens-before. Those need source inspection, targeted annotations
and executable tests; inventing such edges would make defect searches misleading.
The graph does not replace the full test suite or live TCP/RDMA gates.

### Community overview names

Community dots are structural clusters, not directories or proven architectural
boundaries. Names use the dominant file's responsibility (a small reviewed map
in `scripts/graph-community-labels.py`), falling back to its filename. Duplicate
topics add a central symbol, then an anchor hash if necessary. Documentation,
tests and interfaces have distinct prefixes. Tooltips show node count, dominant
files, representative symbols and neighboring communities with edge counts.

Numeric cluster IDs are not stable identities. A prior label is retained only
with a mutual majority of shared nodes and an unchanged topic; splits, merges
and changed responsibilities can legitimately change names. The HTML adapter
checks the pinned export structure and refuses an unfamiliar overview. No LLM
labels or additional inferred call edges are introduced.

Check naming, identity changes and tooltip escaping with
`python3 tests/test_graph_community_labels.py`, in addition to the canonical
rebuild and `python3 tests/test_code_graph.py`.
