# Raw artifact cleanup — 2026-12-01

Repository hygiene audit of source `2a36b7ac91e8737aaff99cb014f7a81db49c881f`; no product behavior or release verdict changed.

Reviewed all tracked paths, file sizes, extensions, tracked-but-ignored paths,
archive contents, raw-output candidates and their consumers. Removed generated
Graphify output/cache files and six standalone raw command/source-inventory dumps.
Existing available Graphify outputs remain local and ignored. The six additional
captures are retained locally under `artifacts/raw-cleanup-20261201/` with their
original relative paths, and are also recoverable from the source commit above.
This cleanup does not rewrite history.

Kept source/reproduction scripts (including the structural-review probe archive),
curated configuration, source manifests, concise aggregate evidence summaries,
and `tests/memory_rule_saved.json`, a reduced regression fixture consumed by
`tests/test_memory_rule.py`. File extensions alone are not evidence of raw data.
Historical findings and reproduction fixtures remain; links to deleted captures
now identify the exact historical Git object. No missing capture implies PASS.

## Removed raw captures

| Path | SHA-256 |
| --- | --- |
| `docs/archive/round5-path-hint-output.txt` | `92f1aba02f200edb73c8eeb61ed64d06378c028726a0a991f1d7cff4d20b872a` |
| `docs/archive/round5-stale-read-output.txt` | `eacc13534e7cd991ed683a08d467f21c65da6ec7055d63d3c43e5c6fd058fdbf` |
| `docs/archive/round6-span-replay-output.txt` | `27438c8f97764c6bea076faedd2d8ca3fcfb8441f993820a5335b34e9ae58ece` |
| `scripts/evidence/v3/inventory_before_D.txt` | `3c0cdfe0b7203642ac3219b56aa972a35947a7f6d9ec7bb863f42ac10ce4d962` |
| `scripts/evidence/v3/inventory_after_D.txt` | `2bb773c30d64191f42182e244a0f5f64bfd4fdd9660c0b1338defff4f1b7bc60` |
| `scripts/evidence/v4/inventory_A_before.txt` | `8ee3503e4fd3a190f8594f937316c535dafa34a4280dd2c9f731fa6e448c3a1f` |

## Verification

Use `git ls-files graphify-out` (empty), `git diff --cached --check`,
`python3 scripts/check_doc_links.py`, and
`python3 tests/test_status_index_bounds.py` from the repository root.
The cleanup changes tracking and documentation only; runtime gates are NOTRUN.

Validation: PASS — no tracked Graphify outputs; staged whitespace check clean;
document link check reports zero dangling links and zero orphan scripts;
all six status-index checks passed. No runtime code changed.
