# Stage 2 rehearsal on devel `f6704c81d` (Task S4, Nov 24)

**Verdict: no gate FAILs at any topology or transport on this commit; every gate that is not PASS is NOTRUN by rule (`topology`, 1 host) or was NOTRUN once because another session's jobs ran on the host (`soak`, both transports) and then PASSed alone.** Not acceptance: no candidate is frozen, nothing here changes a K row, a checklist mark or the ledger. Related: [run map](stage2-run-map-20261122.md) (items, freeze procedure, V2's dry run), [harness H1/H3/H5](stage2-harness-h1-h3-h5-20261123.md).

- **Purpose:** find what would fail if the freeze were today; rehearse step 4 to 6 of the freeze procedure.
- **Tested source:** devel `f6704c81df35664df8b22a2315f4bf6a372772d8` (gzipped `git archive`, sha256 of the tarball `65fd7c40d5239f3e2c8bbad254264406e3de40e4c50fd1d46d44ac51b6dc2d61`), no product or harness change. Matrix `scripts/qualify_matrix.json` sha256 `d2f23be165ec50e806586b5eb5abef2874b90d3f9823b0870cadf46fa4aff13d`.
- **Build:** gcc 11.5.0 on both hosts, `make -j16 efsd efs-fuse efs-mgmt tests/faults/efsd EFS_GIT_ID=<full id> EFS_GIT_DESCRIBE=f6704c81d-cand EFS_GIT_BRANCH=candidate/f6704c81d`, rc 0 twice. `--version` of all four: `f6704c81d-cand (branch candidate/f6704c81d)`. sha256 (`-march=native`, so they differ per host):

| Binary | node9900 | fstor007 |
| --- | --- | --- |
| `efsd` | `3989f059a6e2954e…` | `da065858622f654b…` |
| `efs-fuse` | `5f86e5098d06a157…` | `fa6bf6b8ea614bbd…` |
| `efs-mgmt` | `557e6a632784d5f2…` | `1d390bc676a8bed7…` |
| `tests/faults/efsd` | `4fa61cd2d4b933e7…` | `a3dc77249a5f3b94…` |

  Full hashes are in the raw `build.*.out` files. libfuse: node9900 `/data1/efs/deps/libfuse` (read only), fstor007 a private prefix `/tmp/efs-s4-fuse` with `lib64 -> $HOME/orcd/scratch/efs/orcd-test/deps/libfuse/lib`.
- **Driver checks (step 6), node9900, rc 0:** `qualify.py plan --check` (26 items, 5 topologies OK), `tests/test_qualify_driver.py`, `env_inventory.py --check docs/how-it-works/settings.md` (158 variables, PASS), `gen_settings.py --check` (PASS).
- **Environment:** node9900 (192 CPUs, RHEL 9, Python 3.9.25, TCP loopback) and fstor007 (96 CPUs, RHEL 9, Python 3.9.25, `--rdma-dev mlx5_0`, RDMA loopback), all members on one host on private ports, direct fragment I/O, the matrix's reduced (rehearsal) fixtures (E4 2000 small + 2 x 32 MiB per member, soak 0.25 h rehearsal).
- **Not run here:** `make test`, `make test-all`, anything on distinct hosts, the checklist-default E4 fixture, the 4 h endurance soak, `ior`.

## Reproduction

Prerequisites: the ORCD socket helper; one gzipped archive uploaded to the shared home. On each host (script kept in the raw directory, `build.sh`): extract to `/tmp/efs-s4-tree`, build as above, then per topology in `screen` with `SCREENDIR=$HOME/.screen`:

```bash
python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-N \
  --candidate f6704c81df35664df8b22a2315f4bf6a372772d8 --work DIR/w --out DIR/o \
  --port-base 21240 --private-port-base 21200 [--rdma-dev mlx5_0]
```

(`loopback-3` bases 21240/21200, `-6` 21340/21300, `-9` 21440/21400; TMPDIR `/tmp/efs-s4-tmp`.) Reruns used `--gates identity,soak` and `--gates identity,d3-efs-load` with the same flags. One topology at a time per host; TCP on node9900 and RDMA on fstor007 in parallel. Clean up with `~/bin/edelete --force --delete`. Raw results: `~/efs-artifacts/s4-rehearsal-20261124/` on node9900/fstor007 (shared home; `driver.log`, `out/`, `start.txt`, `end.txt` per run; 3598 files, `SHA256SUMS` sha256 `e90acd6fa5f06754247eb8d547b75e9ceef9ec011b0482d0b1d236ad38d98114`). Trees deleted.

## Results

Wall time of each topology (driver start to end), load average (1 min) at start and end, and overlap with the coordinator's wave 122 gate (13:34 to about 14:20 UTC, `make test` 8 jobs then TSan/ASan on node9900; other sessions' jobs also ran on both hosts, see the soak rows):

| Run | Wall | Load start / end | Gates PASS | NOTRUN | FAIL | Overlapped a wave gate |
| --- | ---: | --- | ---: | --- | ---: | --- |
| TCP `loopback-3` (25 gates) | 3094 s | 1.10 / 4.73 | 23 (+ soak on rerun = 24) | `topology` (rule), `soak` (quiet host, then PASS) | 0 | from `d4-progress` (13:30) to `d1-packing`: yes |
| TCP `loopback-6` (17) | 2500 s | 3.39 / 6.06 | 16 | `topology` | 0 | possibly: started 14:20 as the sanitizer runs were ending; `pgrep` at start found only a `bash` |
| TCP `loopback-9` (17) | 2533 s | 1.18 / 8.69 | 16 | `topology` | 0 | no |
| RDMA `loopback-3` (25) | 2916 s | 4.90 / 9.22 | 23 (+ soak on rerun = 24) | `topology`, `soak` (quiet host, then PASS) | 0 | `d4-progress` to `d1-packing`: yes |
| RDMA `loopback-6` (17) | 2214 s | 3.18 / not recorded | 16 | `topology` | 0 | no (an unrelated `sh` ran) |
| RDMA `loopback-9` (17) | 2224 s | 4.86 / 8.87 | 16 | `topology` | 0 | no |

Per gate, verdict and seconds (every cell PASS unless marked; `topology` NOTRUN at 0 s everywhere: "N members on 1 host(s): not distinct failure domains (A4)"):

| Gate | TCP 3 | TCP 6 | TCP 9 | RDMA 3 | RDMA 6 | RDMA 9 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `identity` | 0 | 0 | 0 | 0 | 0 | 0 |
| `b-checks` | 63 | 66 | 67 | 65 | 66 | 67 |
| `d4-progress` | 1348 | 1426 | 1403 | 1083 | 1089 | 1073 |
| `soak` | NOTRUN 13, then 1054 | skipped | skipped | NOTRUN 14, then 1083 | skipped | skipped |
| `posix-core` | 16 | 16 | 17 | 21 | 24 | 19 |
| `posix-extras` | 45 | 16 | 23 | 40 | 11 | 30 |
| `posix-2client` | 9 | 9 | 9 | 8 | 11 | 9 |
| `posix-durability` | 8 | 11 | 12 | 8 | 11 | 9 |
| `append-failover` | 132 | skipped | skipped | 210 | skipped | skipped |
| `k14-torn-read` | 169 | skipped | skipped | 171 | skipped | skipped |
| `k13-tickets` | 21 | skipped | skipped | 25 | skipped | skipped |
| `fragment-integrity` | 13 | skipped | skipped | 14 | skipped | skipped |
| `gc-reclamation` | 128 | skipped | skipped | 134 | skipped | skipped |
| `ao-readdir` | 13 | skipped | skipped | 9 | skipped | skipped |
| `d5-expiry` | 129 | skipped | skipped | 137 | skipped | skipped |
| `e1-manifest` | 17 | 14 | 21 | 14 | 20 | 17 |
| `e2-client-stop` | 4 | 4 | 4 | 5 | 4 | 5 |
| `b6-member-down` | 81 | 72 | 72 | 77 | 72 | 72 |
| `e3-turnover` | 87 | 87 | 87 | 89 | 94 | 91 |
| `a13-node-addition` | 32 | 26 | 23 | 25 | 22 | 23 |
| `c5-protocol-live` | 2 | 2 | 2 | 2 | 2 | 2 |
| `d1-packing` | 157 | 151 | 155 | 148 | 142 | 141 |
| `d3-efs-load` | 513 | 510 | 511 | 519 | 534 | 525 |
| `e4-scale` | 78 | 71 | 101 | 77 | 92 | 115 |

Classification of every non-PASS cell:

| Cell | Evidence | Class |
| --- | --- | --- |
| `topology`, all six | verdict text above; the matrix itself says "regression evidence only" | NOTRUN by rule (A4 vs the Nov 21 one-host rule; run-map question 1, H2) |
| `soak`, TCP 3, first run (13:52) | NOTRUN "quiet host required; unrelated jobs": the wave gate's `make -j8 test` and a `/tmp/efs-s5-a` efsd | host limit (a rule of the harness), load |
| `soak`, RDMA 3, first run (13:48) | same, `scripts/make_test_summary.sh` and `/tmp/efs-merge122-*` efsd | host limit, load |
| `soak`, RDMA 3, retries at 14:19 and 15:01 | NOTRUN, other sessions' `/tmp/efs-r1-*` and `/tmp/efs-r2-*` (ASan) daemons on fstor007 | host limit |
| `soak`, alone | TCP 3 PASS at 15:46 to 16:04 (1054 s); RDMA 3 PASS at 16:05 to 16:23 (1083 s), load 2.4, no other gate | the gate itself is green |

## Against V2's dry run (`65cc5b54f`, TCP)

| | V2 (Nov 22) | This run (`f6704c81d`) |
| --- | --- | --- |
| `loopback-3` | 21 of 26 PASS; `identity`, `topology` NOTRUN; `soak`, `ao-readdir`, `d5-expiry` FAIL | 23 PASS at once, 24 with `soak` alone; `topology` NOTRUN; `ao-readdir`, `d5-expiry` PASS |
| `loopback-6` | `d4-progress` FAIL ("backlogs not drained within 900 s") | all 16 PASS, `d4-progress` 1426 s |
| `loopback-9` | not finished when read | all 16 PASS |
| Wall | 3229 s, 3270 s | 3094 s, 2500 s, 2533 s |
| `identity` | NOTRUN (no git identity) | PASS everywhere (build id equals `--candidate`, fault-tree sha256 recorded) |

The four V2 failures are gone on this commit; this page did not look into why (the run map names the fixes landed since: K146, K151, K156, K159, K161, K163, K164, K166, K168 and H1/H3/H5), so it does not credit any one fix. `ao-readdir` and `soak` also needed the fault tree, which this build has (H1 preflight PASS).

## What blocks a freeze today, ordered by certainty

1. **`topology` is NOTRUN in all cells** (certain): A2 to A5 cannot be PASS while the gate demands distinct failure domains and the one-host rule stands. A decision (run-map question 1, H2), not a defect.
2. **`soak` needs a quiet host** (certain, scheduling): twice NOTRUN for load from other sessions on the same host, which will also happen in the real run. A frozen run must reserve both hosts (no wave gates or other sessions) for the 4 h endurance soak; the quiet-host rule is the harness working, not a bug.
3. **The `.efs` query tail in `d3-efs-load` is unbounded by the gate** (new finding, sure of the numbers, not of the cause): the gate PASSes on I/O latency (max 0.2 to 1.6 s, limit 10 s) but the longest single `.efs` query was 24.7 s (TCP 3), 20.7 s (TCP 6), 10.3 s (TCP 9), 17.6 s (RDMA 9), 1.6 s (RDMA 3), 0.28 s (RDMA 6) and, on a rerun alone at load 0.2 (`tcp3-d3solo`, node9900, 18425 queries, p99 0.153 s), **13.8 s**. So the tail is not load. Cause not examined (not run: any trace). It looks like a query that waits for a snapshot or a leader change; whoever owns the `.efs` query path should decide whether D42/D3 allow it. No K row exists for it that this session found (graph query only, not a register search); a row is the coordinator's to add.
4. **Not rehearsed, so unknown:** the checklist-default E4 fixture (5000 small, 2 x 256 MiB), the 4 h endurance soak, `make test-all` on the candidate, `ior` scaling (D48 T4, no harness), the gates the matrix skips at 6 and 9 members (`append-failover`, `k14`, `k13`, `fragment-integrity`, `gc-reclamation`, `ao-readdir`, `d5-expiry`, `soak` run once at 3), and every distinct-host run.

## Wall time for the Stage 2 time plan

Measured here, per host, reduced fixtures, with other sessions on the host: `loopback-3` 52 min TCP (3094 s) and 49 min RDMA (2916 s) plus 18 min for the rehearsal `soak` that must run alone; `loopback-6` 42 min TCP and 37 min RDMA; `loopback-9` 42 and 37 min. One host, all three topologies and the soak: about 2.5 h TCP and 2.3 h RDMA, run in parallel on the two hosts (about 2.5 h). The run map's 0.9 h, 0.9 h and 1.3 h per topology are slightly low for `loopback-3` and `-9`; `d4-progress` (18 to 24 min per topology and transport) is the largest single item and `d3-efs-load` (8.5 to 9 min) the second. The 4 h endurance soak and the checklist-default E4 are on top, as the run map says.

## Limitations

Nothing here ran on a frozen candidate or on distinct hosts. TCP numbers are node9900, RDMA numbers fstor007 only. Loads in the table are the 1-minute average at start and end, not a series; `uptime` of every run is in the raw `start.txt` and `end.txt`. `make test` and the sanitizer gates were not run (the coordinator's wave gate covers them). The `d3-efs-load` tail was measured once alone, on TCP at 3 members. The overlap column for TCP 6 is approximate: the coordinator's message gave 13:34 to about 14:20 UTC for the `make test` and the sanitizer runs together.
