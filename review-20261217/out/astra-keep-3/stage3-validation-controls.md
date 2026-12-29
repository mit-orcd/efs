# Stage 3 validation controls and failed attempts

Historical measurements, reviewed December 28, 2026. No reruns or new release verdicts.
Figures describe only the stated builds. Missing counters are unknown. All source
folders below are relative to `2026-11-25/efs-stage3-review-20261125/outputs/`
in the Codex workspace. The retained archive directory is
`2026-12-18/read-the-efs-tracker-check-for/part3/stage3/` in that workspace.
Its `archives.tsv` lists SHA-256 digests. Each full archive preserves the original
folder under `outputs/`. Restore to private scratch when needed. The historical
drivers contain site paths. For a repeat, use fresh approved local stores and mounts,
check binary hashes and leader placement, and collect receipts before stopping
only the private processes. No historical store or live service is a test fixture.

## December 7 read dispatch experiment

The original RDMA startup on ORCD was refused. The live-port experiment
ended with result exit 1, recovery exit 0 and finalized 0. Treat the
hardware comparison as NOTRUN. The six observations below came from the
**AMD TCP loopback** test only. Source was the 80812afd archive, SHA-256
`814b7330e0e6a124a844eadc3de9eab5ef0a0ede21cd9aac69606a6e076bf983`,
with the private `dispatch.patch` for B. See `p3e-dd-ab-20261207` and
`p3e-orcd-rdma-20261207` in `writer-controls.tar.zst`.

| Run | Build | Read seconds | Instrumentation |
|---|---|---:|---|
| a1 | stock | 19.2455 | plain |
| a2 | stock | 20.0368 | strace |
| b1 | pair | 18.0918 | plain |
| b2 | pair | 18.4361 | strace |
| b3 | pair | 18.1722 | plain |
| a3 | stock | 18.1868 | plain |

Use `build-amd.sh` and the sequence in `run-amd-ab.sh`. Prepare one 10 GiB
fixture with a final fsync. Verify its digest and 1 MiB mount read setting.
Read with `dd if=FILE of=/dev/null bs=1M count=10240 iflag=fullblock` on each
new mount, 120 s limit. Trace only read and close on the two indicated trials.
Run `python3 analyze.py` to compare the before/after file status and count
successful reads. The two plain observations per build do not establish
a stable gain.

## Progress and durability

| Test | Host and build | Observed outcome | How to repeat |
|---|---|---|---|
| K208 client | fcstor010, e0516c81d versus 5729a11d6 | Both returned EIO twice in 45 s storms. The candidate had 1,111 STALE replies, no chunk reuploads and failed at 30.03 s in the 8 MiB case | Use the native loopback TCP FUSE setup and unarmed fault-capable daemons from `k208-astra-20261202/sealed.tgz`. Overwrite the retained range beside repeated shrinks. Check fsync and bytes with the original 30 s limit. Hold the client experiment. |
| K208 durable prefix | fstor007, 3ba67f73b on the diagnostics lane | The healthy 30 s fsync reproduction closed in this proposal. Reverse-direction truncate still refused at eight seconds. Native K122 exceeded its 1 s bound in the 1,034-test lane | Use `k208-durable-20261202/HANDBACK.md` and the mounted shrink storm in both directions. Check prefix, size and EOF without extending the deadlines. |
| K208 model | 484e8f5fd, offline | The 56565 oscillation expired at 2,005 ms. Renewing on every change gave 3,208 ms and failed the 1,800 to under 2,600 ms check | In `k208-epoch-review` run `python3 model.py`. Integer model only, no RPC timing. |
| K237 | a8b663375, fcstor012 and fstor007-mgmt | Native 1 failure in 1,032 on fcstor012, K122 1.28/1.00 s. Separate 1,032/0 on fstor007-mgmt. Live hardware RDMA outside scope. TSan 107/0 and ASan/UBSan 122/0 on fcstor008 and fcstor011 | Use the frozen launcher and final prepared-append fixture in `k237-astra-20261202/final`. Run the ordinary gate and ten mounted supplemental checks. Preserve the initial timing failure separately from the quiet repeats. |
| K374 | Apple arm64, 0418c3127 | Synthetic cases 3–7 returned STALE (-14). First two cases kept the ID | Apply the test-only patch from `k374-resend` and run `python3 tests/test_k374_resend.py` with GNU11-compatible cc. No mounted test or persisted writes. |
| AMD mtime | AMD, candidate eb4b00cd9, merge 457d35b51 | FAIL, all three final unprofiled attempts hit the original 15 s timeout | Run `tests/posix/posix_suite.py MOUNT --suite all --filter mtime_monotonic_many_writes --jobs 1 --timeout-s 15`. Compare unprofiled cases with `amd-mtime-profile-20261203/close-durable-01/argv.json`. |
| Windows mtime | local integration e0516c81d | Investigation superseded by merge. No repair PASS. Historical Windows failures and Linux gaps remain | Use the retained `windows-mtime-fix-20261130/CURRENT.json` source and frozen replay manifests. See `docs/status/2026-12/windows-mtime-integration-20261202.md`. |

The K208 client, model, K237 and K374 records are in `rename-controls.tar.zst`.
The AMD profiles are in `test-controls.tar.zst`. The durable K208 and Windows
replay folders remain separate. The December 1 sanitizer automation in
`sanitizer-efficiency-20261201` used candidate 57cd2dfb8 and graph-only
01c3249e6. Rebuild with `sh scripts/rebuild-code-graph.sh`, check all 2,933
manifest inputs, and run `python3 tests/test_code_graph.py`. All 15 passed.
This result covers tooling only.

## Windows MariaDB controls

Use `9ade1e880f5f31cc0a9ee6cf61b07ce044a9e03c` and compare the application
ledger with the acknowledged set after reopen. Keep workload success and
closure separate. The archived Windows receipts do not identify a physical
machine in this table. See `windows-mariadb-1h-20261204` and
`windows-mariadb-rotation-20261204`.

| Arm | Duration and intervention | Result |
|---|---|---|
| Baseline | One hour | 36,000 acknowledgments, reopen PASS but closure unverified, overall FAIL |
| Separate node loss | 1,196 acknowledgment records | FAIL, management status exited 1, reopen NOTRUN, orderly stops complete |
| Rotation | Four clients, 10 transactions/s for one hour, interrupt nodes 3, 1, 2, 3, 1 in that order | PASS, 36,000 distinct acknowledgments, five above 1 s, zero SQL errors. Reopen and owned stops verified. |
