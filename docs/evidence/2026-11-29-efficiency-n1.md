# W171 N1 — restore the bounded status landing page

Current integrated qualification and remaining gates: [parent record](2026-11-29-efficiency-fixes4.md).
The source-specific local results below remain historical; later Linux results
are recorded once in that parent record.

Verdict: **PASS documentation correction and local documentation controls**.
Purpose: address [N1 in the fourth review](2026-11-29-efficiency-review4.md)
under existing [W171](../status/2026-11/structure-plan-20261102.md).
Tested base: `d7529ac5aac908da18fec46b11508f4c4463978d` plus the N1 documentation,
bounds checker and regression/reproduction scripts in this change. No product
binary or build identity changes; no Linux, sanitizer, live-performance,
Stage 3 or alpha gate is run or accepted here. W173 product qualification is
owned by the [follow-up work queue](../status/work-queue.md).

The landing page is 58 lines, with ten Current efforts, against phase 1a's
under-120-line and at-most-ten-effort bounds. Each row names one verdict home;
nonfeatured efforts remain reachable through the queue, catalog, K register,
month ledgers and the complete [historical index checkpoint](../status/2026-11/ledger/20261129-007-status-index-checkpoint.md).
The prior base actually contains 243 lines (the earlier review counted 241).
All 243 original lines and 154 Markdown-link occurrences are preserved in that
single dated ledger entry. Relative links alone are rebased; reversing them
recovers the entire original byte-for-byte, including source IDs, failures,
open gates and the historical run claims. No owner evidence verdict is rewritten.

K174 routes directly to [its authoritative disposition](../status/k/K174.md):
VERIFY, blocks alpha yes, wave 130 gate `31cc06b36`, candidate run owed.
The dated R3 page now labels its original unmerged/no-gate verdict as a
historical pre-merge checkpoint, without changing its original test results.
The fix `acc5047f0` is an ancestor of the tested base. Other old Current
narratives are retained as historical evidence, rather than inferred closures.
The ten new routes were checked individually against their owners: W173 is in
progress with only third-fixes qualification completed; W171 remains in progress;
the alpha checklist retains per-row acceptance; launcher qualification requires
fresh admission and authorizes no restart; G/H, append and T1/T4 are scoped
source-bound qualifications; K170 is explicitly historical; W123 remains not
accepted and warns that its dated process inventory was not revalidated.
Earlier efficiency reports remain linked through the latest completed report
and the checkpoint; their source-specific failures and NOTRUN gates remain intact.

Reproduce locally from this change with Python 3, Git and the repository's
normal documentation-tool prerequisites:

```sh
python3 scripts/evidence/efficiency/status_index_preservation.py
python3 tests/test_status_index_bounds.py
make docs-check
```

The [preservation reproducer](../../scripts/evidence/efficiency/status_index_preservation.py)
reads the recorded base through Git and reverses only the archived relative-link
rebasing, then checks complete text equality and K174 ancestry. The bounds
regression covers the real index, 119-line positive/120-line negative controls,
ten/eleven-effort controls (including renamed headers and optional outer pipes),
inline code containing pipes, pipe-containing prose, fenced fake rows and rows
outside Current. Table recognition uses header/separator structure rather than
a specific column label. The gate reads only the landing-page path; it does not
apply its bounds to the historical checkpoint or generated ledger. `scripts/check_doc_links.py` applies the bounds in the
existing docs gate; no new Makefile registration is needed.
Environment: local macOS arm64, Python 3.15.2; no daemon, mount, transport,
cluster topology, buffered/direct I/O, fixture quota or workload concurrency.
There are no runtime fixtures to clean up. Raw command output and the complete
preservation map are outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes4-20261129/n1/`.

Local results: preservation PASS; six bounds regression tests PASS. The first
`make docs-check` attempt FAILed only because generated architecture mirrors
were stale after documentation edits. After local `python3 docs/gen-architecture-full.py`,
`make docs-check` PASSed, including zero dangling links and zero orphan scripts.
Both attempt logs are retained; generated mirrors are left uncommitted for the
parent to regenerate against the integrated source.
Graph and generated architecture regeneration belong to the parent integration;
this change does not claim those regenerated artifacts or product gates.
