# test_pack_dup_candidate duration variance (18 to 76 s)

**Purpose:** find why `tests/test_pack_dup_candidate.py` took 18 to 76 s over 35 gates (75.6 s against its 75 s budget in wave 101). **Verdict: PASS** (cause named, fixed in code, A/B and mutant measured).

## Cause

Not load. The test needs two candidate entries for one inode in different pack epochs. The epoch is `publish time / EFS_PACK_EPOCH_S` (60 s, a compile-time key-format constant), so the test rewrote its files every 2 s until a round fell in a later wall-clock minute than an earlier round. That wait is the start time's phase within the minute: 0 to 60 s, uniformly. The other phases are constant (about 3 s setup, 10 s minimum age, 1 s drain). In every run the "rounds" phase was a whole number of 2 s steps from 2 to 48 s and explains the whole spread; the host was idle (load average 0.2 to 0.95, no `make_test_summary`, `efs-merge*` or `efs-U*` process in any of the 36 runs).

## Fix

`EFS_FAULT_PACK_EPOCH_S` (1..60, read only in `EFS_FAULTS` builds, cached once, anything else aborts) via `efs_pack_epoch_s()` in `include/efs/pack_mapping.h`. It replaces the constant at the two places that derive an epoch (`src/meta/meta_apply/publish.c`, `src/server/packer.c`). Product builds keep 60 s. The test sets 4 s, so a boundary arrives within 4 s. The test now prints a `phases:` line. Row added to `docs/how-it-works/settings.md`. The header's "never a runtime setting" rule still holds for products; the fault knob follows `EFS_FAULT_PACK_MIN_AGE_MS`.

## Evidence

Host node9900 (192 cores, idle), `EFS_FAULTS` daemon `tests/faults/efsd`, 3 efsd and one efs-fuse on loopback, libfuse `/data1/efs/deps/libfuse` (read only). Source: base = `89dd5e3aa` (devel `9ea2796ce` plus the phase print; no source change); fix = `544d99564`. Built with `EFS_FUSE_PREFIX=/data1/efs/deps/libfuse make -j8 efs-fuse efs-mgmt tests/faults/efsd`. Runner `scripts/evidence/pack-dup-variance/runab.sh`; raw logs are in `~/efs-artifacts/packvar-20261118/` on node9900 (not in Git; hashes in `SHA256SUMS` there).

| tree | runs | total s (min / median / max) | rounds phase s |
|---|---|---|---|
| base, 6 consecutive | 34.4 60.3 58.8 60.3 60.7 58.6 | 34.4 / 60.3 / 60.7 | 20.1 46.1 44.1 46.1 46.1 44.1 |
| base, 6 alternating | 20.8 40.5 42.5 42.5 42.9 44.5 | 20.8 / 42.5 / 44.5 | 6.1 26.1 28.1 28.1 28.1 30.2 |
| fix, 6 alternating | 19.0 18.6 16.5 17.1 16.9 17.1 | 16.5 / 17.1 / 19.0 | 4.1 4.1 2.1 4.1 2.1 2.1 |
| mutant (fix tree, `EFS_PDC_EPOCH_S=60`, old path) | 39.9 57.7 62.1 | 39.9 / 57.7 / 62.1 | 24.1 44.1 48.1 |

Spread: base 20.8 to 60.7 s (40 s), fix 16.5 to 19.0 s (2.5 s). Worst case 60.7 s to 19.0 s. All runs rc 0.

## Reproduce

Build the three binaries as above in a `git archive` tree, then `scripts/evidence/pack-dup-variance/runab.sh <label> <rounds> <tree...>` alternates trees; the mutant is `EFS_PDC_EPOCH_S=60 python3 tests/test_pack_dup_candidate.py`. Clean up with `edelete --force --delete /tmp/efs-packvar-*`.

## Not verified

- Only node9900; fstor007 not run. Base is devel plus a print, not literal devel.
- The test's budget row in `tests/budgets.tsv` was not changed (budgets only move down; the coordinator should lower it from measured data after a gate).
- The unfixed-server regression this test guards (backlog stuck at 2 x FILES) was not re-checked against a source mutant of the packer; only epoch timing was mutated.
- Packer scan order with a 4 s epoch (oldest epochs first) is only exercised by this test's 24 files.
