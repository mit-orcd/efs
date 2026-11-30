# D39 coverage and test efficiency qualification

Purpose: preserve the complete native gate while restoring D39 random coverage,
ending retained-store GC restart grace early only after reported formation and
verified storage recovery (fresh and preferred-leader startup retain their
original grace), and
reading K121 node logs once per paired polling observation.

Status: **qualification in progress; not a PASS verdict**. Tested source and
binary identities, original failures, corrected runs and remaining gates will
be recorded here before merge. Product code and existing time limits are unchanged.

## Reproduction

Run `scripts/evidence/test-efficiency/run_gates.py` in a fresh Linux checkout:

```sh
python3 scripts/evidence/test-efficiency/run_gates.py --phase build --jobs 8 --output /tmp/efs-evidence-build --scratch /tmp/efs-scratch-build
python3 scripts/evidence/test-efficiency/run_gates.py --phase focused --jobs 8 --output /tmp/efs-evidence-focused --scratch /tmp/efs-scratch-focused
python3 scripts/evidence/test-efficiency/run_gates.py --phase full --jobs 8 --output /tmp/efs-evidence-full --scratch /tmp/efs-scratch-full
python3 scripts/evidence/test-efficiency/run_gates.py --phase live --jobs 8 --output /tmp/efs-evidence-live --scratch /tmp/efs-scratch-live
```

Each output must be new and outside the checkout. Use a short private scratch
path, such as `/tmp/efs-te/full`, so nested Unix-domain socket names fit Linux
path limits. Build from that exact source
before the other phases; retain matching build and gate identity manifests.
Prerequisites: Python 3.9+, compiler, libfuse3, usable `/dev/fuse`, libibverbs,
valgrind headers, EFS cluster scripts, and normal native build dependencies.
Set `EFS_FUSE_PREFIX`, `PKG_CONFIG_PATH`, `LD_LIBRARY_PATH`, `CPATH` and
`EFS_CLUSTER_SCRIPTS` to verified dependency locations. Do not inherit Python,
preload, test selector, sanitizer, timeout or make overrides.

The live phase creates four loopback TCP daemons, two private parent directories
and buffered FUSE mounts per mode. It preserves each mode's default fixture
size, per-daemon quota and internal deadlines. Modes are ordinary GC, WAL-tail
recovery, KV-WAL persistence, applied-checkpoint replay, expiry, session append
and deferred close, plus an explicit cursor-mode replay. The full native recipe
includes all nine K121 scenarios.
The focused phase runs the dispatcher/worker regressions and real D39
three-shard model with three bounded workers per shard, plus the unsharded
serial model. Each native D39 shard reserves three outer-pool CPU slots; its
existing 45/25/10-second limit is unchanged. All named tests, negative controls
and 90 seed/topology pairs remain. The three-shard seed split is 18/9/3 at
the default 30 seeds, with the heaviest exhaustive case on shard 0. An outer watchdog records timeout as failure; it never converts
partial execution into PASS.

Use an otherwise idle host; retain host load and competing-work observations.
Audit `summary.txt` and `timings.tsv` separately for NOTRUN and OVERBUDGET rows;
a zero wrapper exit alone is not proof that every budget passed. Preserve all
original failures. Do not claim an end-to-end speedup from isolated fixtures.

After retaining text logs, manifests, hashes and summaries outside Git, verify
that all private mounts and processes have stopped, then delete only the named
scratch/build trees. Dependencies shared with other sessions must remain.
