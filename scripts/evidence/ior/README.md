# ior scaling harness (D48 / H6)

Measures ior throughput against the member count, with N members on one host.
Page and results: `docs/status/2026-11/ior-scaling-baseline-20261124.md`.

- `scripts/evidence/ior/build_ior.sh TARBALL SHA256`: builds ior 4.0.0 under `$HOME/efs-tools/` with the MPICH of `~/anaconda3`; refuses a tarball whose sha256 differs.
- `scripts/evidence/ior/ior_scaling.py run|summarize|selftest`: one run = fresh stores, N members on private loopback ports, one mount, easy write, easy read, hard write, hard read, unmount, stop. Writes `result.json`, the raw ior output, the member and client logs and 1 s CPU/disk/memory samples per run. `summarize` prints the median/min/max table and the D48 verdict (the median is higher at each step by more than the larger of the two run-to-run spreads, max minus min, at least three runs).
- `scripts/evidence/ior/disk_ceiling.sh DIR SIZE`: fio ceiling of the backing directory, outside EFS.

The tree passed to `--tree` must be a production build from `git archive` (`make efsd efs-fuse efs-mgmt EFS_GIT_ID=...`), not the fault build. Run it in `screen`; never while another gate or measurement runs on the host (the harness records `uptime` and the gate processes with every run).
