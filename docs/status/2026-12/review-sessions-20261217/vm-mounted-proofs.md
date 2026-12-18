# Mounted proofs on the Mac's VMs, devel `ecef20606d66` (Dec 17-18 2026)

Build: clean `git archive` of devel `ecef20606` in `/data1/efs/src/ecef20606d66-vmproofs` on xefs1 (copied to xefs2, xefs3), `make libfuse LIBFUSE_VERSION=3.18.3` (the host's private libfuse, no EFS_FUSE_PREFIX), `EFS_FAULTS=1 make`, `EFS_FAULTS=1 make tests/faults/efsd tests/faults/fullwait-client`. VMs x86_64 (xefs1 23 GB RAM, xefs2/3 2 GB, 2 vCPU), login admin, no sudo used, no clock change, no package install. TCP loopback, ports picked by the kernel (none in 17000-17999). Tracker hold: session `vm-mounted-proofs`, hosts xefs1-3, released. Each run: TMPDIR and EFS_STORE_ROOT = `/data1/efs/runs/<name>`, run inside `screen`. Different hosts ran at the same time (K208 on xefs1 while others ran on xefs2/3); the six-at-a-time K208 test shared xefs1 by design. Wall time is the whole script (daemons start and stop included).

Nothing was created with sudo. After the runs the run, mount and log dirs and the source tree (names above) and `~/run.sh`, `~/k208six.sh`, `~/.screen` were removed on all three VMs. Efs1-3 (1 GB RAM) were not used.

## Verdicts

| Row | Command | Runs | Verdict | Host | Wall |
|---|---|---|---|---|---|
| K208 | `scripts/evidence/k208/mounted.py together` (all cells incl. pinned) | 1 | **green**, `0 RED []`, 33 ok lines | xefs1 | 263.2 s |
| K208 | `mounted.py split` | 1 | **green**, `0 RED []` | xefs1 | 265.7 s |
| K208 older | `tests/test_k208_shrink_beside_fsync.py` | 21 (18 six at a time, 3 alone) | **RED 21 of 21**, only on "tested nothing" | xefs1 | 23.0-31.6 s |
| K171 | `tests/test_k171_close_slow_put.py` | 5 | green 5/5 | xefs2 | 22.7-23.4 s |
| K249 | `tests/test_k249_slot_put_mounted.py --work --out --build-root --source-id` | 5 | green 5/5, `{'stored': 10}` each | xefs3 | 7.1-7.8 s |
| K220 | `scripts/evidence/k220/mount_check.py <tree> --check`, `EFS_EVIDENCE_PORTS=29000-29400` | 3 | green 3/3, `PASS` | xefs3 | 3.8, 4.3, 4.6 s |
| K282 | `tests/test_k_repeat_shrink.py` | 2 | green 2/2 | xefs2 | 8.4, 6.6 s |
| K335 | `mounted.py together pinned` | 3 | green 3/3, `0 RED []` | xefs2 | 11.4, 12.3, 12.6 s |
| K338 | `tests/test_k338_hidden_write.py` | 3 | green 3/3 | xefs3 | 16.2, 16.4, 17.2 s |

Caveat (Dec 17, wave 964, Codex 521): the K249 driver can report PASS on an error-only series and its one-byte case misses M and the size; the K249 line above is weaker evidence than it reads, and a stricter cell is owed ([K249](../../k/K249.md)).

Candidate-group times to use (this hardware): K208 together/split about 4.5 min each; K171 23 s; K249 8 s; K220 5 s; K282 8 s; K335 12 s; K338 17 s; old K208 test 30 s.

## K208 older test: RED, reported to the tech lead

All 21 runs exit 1. Each prints `K208 shrink beside fsync: FAIL` with only `X: A logged N stale rounds, under 1 (or 5): the cell tested nothing`, in these cells: single, large and chunk in all 21 runs; storm over in 17; burst in 16 (some runs logged one to three rounds, still under 5); storm first once (run 20). No `pwrite()`/`fsync()`/`close()`/`ftruncate()` error, no data mismatch, no "stale rounds spent 2000 ms or more" line. The 2,000 ms bound was never hit.
- Longest `fsync()` per run 0.018-0.091 s (largest: run 1 burst 0.086, run 19 0.091).
- Stale rounds: 470 `report-stale` lines in all A logs of the 21 kept work dirs, every `pull_ms` between 1 and 78 ms (most 2-25 ms). None near 2,000 ms, so which wait it was (writer-view wait removed by c942afae2, or K336's other-group lane wait) does not arise.
- Longest `pwrite()`: the test does not print it and the green-path output has no per-round list; no instrumentation added, so not recorded. Per-round pull_ms come from the kept A logs, not the test's own output (it prints the longest per cell).
- Reading (not verified): since the Dec 11 fix a shrink that cuts none of A's bytes does not make A's publication stale, so the test's "A was refused" precondition (`refused=1`, `BURST_REFUSED=5`) fails. mounted.py is green both ways. Not rerun, test not changed. Raw logs of the 21 runs: `vm-k208old-logs/` next to this page (`.log` and `.res`).

## Key lines

- K208 together: `ok together noncut chunk 2` ... `ok together killed`, last line `together: 0 RED []`; split: `split: 0 RED []`. Both ended with `[harness] cleanup: ... fusermount3 -u failed ... ` for mounts a and b (lazy unmount in the harness cleanup, as in K338 below).
- K171: every run `close: errno=0 after 20.0 s`, `close report_ms=[10011]` (10008-10020 over the five), `K171 close slow PUT: PASS`. First Linux run of K171: green, no reopening.
- K249: `K249 slot-put mounted: PASS {'stored': 10}` each (10 iterations, every `fsync_rc` 0 with `n_byte 'B'`, outcome `stored`).
- K220: `mount.fuse3 -o rw` and `-o rw,suid` exit 1 with "mount option suid is refused"; `-o rw,nosuid` and `-o rw,nosuid,nodev` mounted with `nosuid`; `mount -t` and fstab cells (6) NOTRUN "needs uid 0" (admin, no namespace used); `PASS`.
- K282: `PASS: 40 shrinks of one file, every ftruncate() returned 0, the slowest took 0.12 s` (run 1) and `0.58 s` (run 2). Mount went away with a plain umount in both runs: the harness printed no lazy-unmount cleanup line (it prints one only when `fusermount3 -u` fails); no `fuser -vm` needed.
- K335: four pinned cells each run (group 0, group 0 move, group 2, group 2 move): `B waited True, A ['0'], B ['0'], size 2097152, ... EBUSY before that 0 times`; `history retires applied: 0`.
- K338: `k338 hidden write: PASS (the write waited 3.0 s and then returned 131072)` x3. Each run's harness cleanup logged two lines `fusermount3 -u failed (efs-fuse exit None, users ['<pid>']): lazy unmount, now gone` for mounts A and B (A is the SIGSTOPped faults client); no leftover mounts or processes after.

## Not covered

K220's root cells (`mount -t`, fstab: needs uid 0 in a namespace with a bind-mounted efs-fuse wrapper; namespaces not allowed). Longest `pwrite()` of the old K208 test. efs1-3 not used (1 GB RAM).
