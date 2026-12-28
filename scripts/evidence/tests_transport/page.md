# Which transport the mounted tests use when RDMA is asked for, December 28, 2026

**Verdict: @TCP@ test scripts set TCP in their own source, so an outside `EFS_TRANSPORT=rdma` does not reach them.** Read on
`devel` `9f147251d8d7`; nothing was run. Regenerate: `python3 scripts/evidence/tests_transport/table.py`
(its text comes from `scripts/evidence/tests_transport/page.md`).

@COUNTS@

Covered: every script in `tests/budgets.tsv`, `tests/live` and `tests/posix` that mounts or starts daemons.
`*` not in `budgets.tsv`. `†` starts daemons, mounts nothing.

- **follows:** nothing in the source overrides the outside setting. **own switch:** takes its own option or variable
  (TCP unless given) and ignores `EFS_TRANSPORT`, so it runs TCP here. **drops it:** filters `EFS_*` out, so the product's `auto` picks.
  **starts no cluster:** runs on a mount it is given, or on stubs.
  **not determined:** the reading found no start of a daemon with the outside environment; count none of them as RDMA.
- `test_fixture_interrupt.py` (stubs) already refuses a hard-coded transport in `test_ao_readdir_live`,
  `test_dir_ops_busy`, `test_k22_leader_admission`, `test_k22_snapshot_import` and `test_w130_dir_fault`.
- **How far to trust it:** a text reading, not a run. It agrees with the `MEMBER-TRANSPORT` lines of the 12 files of
  this table that ran in the lock rounds on fcstor003 (`d184-held-answer-design.md` on branch `claude/d184-held-answer`).
  A test that imports another one's helper is classed by the helper's line (`via`), which can be wrong.
- **One disagreement:** `live/fragment_integrity.py` sets TCP (via `live/ticket_put.py:116`, unchanged since the 1.0.1
  gate commit), yet the [1.0.1 gate page](gate101-final-run-20261225.md) says its daemons logged `mlx5_0`. The test removes its logs when it passes, so that reading may come from another
  cluster's logs; not resolved.

## Pages that say "over RDMA"

- [1.0.1 results](gate101-final-run-20261225.md), "a whole `make -i test-long` ... on node9900 over RDMA": the list holds
  the TCP-forcing tests below, so at most the "follows" ones ran on RDMA; no transport proof is cited. The three
  reds named there (K133, K211, K432 tests) are all "follows".
- Batch groups OR, SIR and the other own runs: each repetition needs every `MEMBER-TRANSPORT` line on RDMA
  (`candidate_run.rep_unshown()`, since November 26), so a TCP-forcing test cannot pass as RDMA there.
- [1.0.1 notes](../../release-notes/alpha-1.0.1.md), "the POSIX suites over TCP and over RDMA": holds; part 5 checked the
  transport and the POSIX suites set none themselves.
- [1.0 notes](../../release-notes/alpha-1.0.md), L25, "POSIX suites over RDMA with three members on three hosts": no
  TCP-forcing test in it, but [its gate report](release-gate-d6c2a095ec2a-20261221.md) cites no transport line.
- 1.0.1 part 5 per step ("RDMA shown on 27 steps"): the three TCP steps are declared. For the other 27,
  `candidate_run.cell_unshown()` reads the shared cluster's logs and a step's own logs **only where it kept some**; a
  step with a private cluster and no kept log passes on the shared ones. Which steps kept logs was not checked.

Not covered: claims about single tests (K rows, defect pages) and pages before December other than the above.

@TABLES@
