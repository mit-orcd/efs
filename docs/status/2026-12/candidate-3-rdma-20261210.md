# Candidate 3, RDMA half: frozen commit `2e855776f` (Dec 10)

The RDMA groups of the [candidate run plan](../2026-11/candidate-run-plan-20261124.md) on `2e855776f0988995a1632c77a146cb250e3d9fcc`, hardware RDMA (`mlx5_0`, RoCE) on fcstor012 and fcstor013. The TCP half runs in another session and is not judged here.

## Result

**FAIL: one test, `k21-seven-clients` in group OR.** All other groups passed.

| Group | Host | Verdict | Wall |
| --- | --- | --- | ---: |
| Q6R | fcstor012 | PASS | 3260 s (ceiling 3300 s) |
| Q3R | fcstor012 | PASS | 4525 s |
| Q9R | fcstor012 | PASS | 3126 s |
| OR | fcstor012 | **FAIL**, `k21-seven-clients` rep 1 rc 1 | 3845 s |
| SIR | fcstor012 | PASS | 6966 s |
| SR (4 h soak) | fcstor013 | PASS: every acknowledged version and append exact on both mounts; memory trend NOTRUN (needs 12 h) | 14614 s |

Per K row: 34 plan rows have a check in these groups. In 33 every RDMA check passed; their remaining checks (TCP, unit tests) are still owed. One, [K031](../k/K031.md), reads FAIL because the plan charges it all of OR. The driver's own `--combine` over these two attempts therefore says **PASS 0, FAIL 1 (K031), NOTRUN for every other row** until the TCP attempts are added.

SC is a TCP group in `scripts/candidate_groups.tsv`, so SC over RDMA is not owed (extra data below).

## The failure: `k21-seven-clients`

Three members on one host, seven mounts spread over them, each running `tests/posix/posix_suite.py MOUNT --suite all --jobs 8 --timeout-s 30` at once. This is the shape of [K021](../k/K021.md) (blocks alpha). The plan judges K021 only through group Hc over TCP, so this FAIL is charged to K031 alone.

**What a program saw:** on one of the seven mounts, two tests did not finish within their time limits. No system call was reported to return an error, and no wrong data was reported. The other six mounts passed, and all seven unmounted cleanly in under 2 s.

| Test | POSIX calls | Limit | Measured |
| --- | --- | ---: | --- |
| `dir_many_files` | in one directory: 300 times `open(O_CREAT)`, `write` 1 byte, `close`; `listdir`; 300 `unlink`; `listdir` | 75 s | interrupted at 75 s |
| `names_crazy_dirs` | for each unusual name: `mkdir`, create and write a file inside, open and read it, `listdir`; then `unlink` and `rmdir` each | 30 s | interrupted at 30 s |

The suite records no time for a test that passes. A whole seven-suite run took 79, 76 and 93 s in the three passing reruns and 96 s in the failing one, so these two tests were stalled or very slow while the rest of the same mount's tests completed. Which call was waiting is not known.

| Run | Result | Client and member | Leaders of metadata groups 0 and 2 |
| --- | --- | --- | --- |
| fcstor012, in OR | rc 1, 95 s | second client (`m1`, member 2). Test names lost with the work directory | not recorded |
| fcstor013 rerun 1 | rc 0, 79 s | - | member 1 and member 2 |
| fcstor013 rerun 2 | rc 0, 76 s | - | not read |
| fcstor013 rerun 3 | rc 0, 93 s | - | member 1 both |
| fcstor013 rerun 4 | rc 1, 96 s | first client (`m0`, member 1): the two tests above | member 1 both |

In rerun 4 the failing client's RDMA counters show at most 10 `stalls` (other clients of that run 3 to 9; the same client in passing rerun 3, 5) and 0 `violations` on every client. These do not single out the transport.

**Earlier candidates.** Candidate 1 (`de9775ccc`, fstor007): OR passed, so this test passed; no per-test times were kept. Candidate 2 (`d1b39f19b`, fstor007): all seven suites exited 1, [inferred](candidate-2-d1b39f19b-20261207.md) to be the old `O_APPEND` test expectation, and the suite output is gone, so whether these two tests passed there is unknown.

**Cause against devel: not established.** No existing row was found that explains it.

| Checked | Why it does not explain this, or cannot be excluded |
| --- | --- |
| [K270](../k/K270.md) (RDMA reply copied once) | Only file-data reads (`src/client/read.c`) use the new destination, and `dir_many_files` reads none. Every request does run the new clearing call when its connection is released (`efs_client_conn_release`), and `names_crazy_dirs` reads a file. Not excluded; nothing points to it. |
| [K269](../k/K269.md) (repeated `GETATTR` answered from the last result) | On the path of these calls. Not excluded. Its own gate `k269-getattr-reuse` passed in Q3R, Q6R and Q9R. |
| [K263](../k/K263.md) (read validation overlapped) | Read path. `dir_many_files` does no `read()`; `names_crazy_dirs` does, so not excluded for that test. |
| [K260](../k/K260.md), [K257](../k/K257.md) (upload scheduling at flush) | Each file is one byte, so one chunk per `close()`; K257 keeps a flush of 32 chunks or fewer as one batch. No evidence either way. |
| [K275](../k/K275.md), [K279](../k/K279.md) (reply and wakeup waits) | Measured on `rename()` in milliseconds. Neither test renames. |
| [K276](../k/K276.md) (resolve scans unrelated rows) | Measured at 12 to 31 µs per scan; too small by itself. |
| [K256](../k/K256.md) (create rate about halves when one member leads both metadata groups; measured over TCP on amd) | Matches the placement in rerun 4, and may add to the slowness. It does not by itself explain it: rerun 3 had the same placement and passed, and K256 records no long call. |
| [K290](../k/K290.md) (forwarded PREPAREs) | The extra waits occur when a member does not lead both groups; in rerun 4 the slow client's member led both. The fix is not in this candidate. |
| 50 ms Raft heartbeat stall suspected on K290 | No per-call timing was captured. Cannot be confirmed or excluded. |

In rerun 4, member 1's log has no gap longer than about 1 s between 02:16:10 and 02:17:38, so that member as a whole did not freeze.

No time limit was raised and no sleep added.

## Speed, next to earlier candidates

**The hosts differ (fstor007 then, fcstor012 and 013 now) and so does the code, so none of this is shown to be a regression.**

Group wall time:

| Group | Candidate 1 (fstor007) | Candidate 2 (fstor007; SR, SIR on fcstor010) | Candidate 3 |
| --- | ---: | ---: | ---: |
| Q3R | 4431 s | 4424 s (FAIL) | 4525 s |
| Q6R | 2719 s | 2754 s (FAIL) | 3260 s |
| Q9R | 2751 s | 2749 s (FAIL) | 3126 s |
| OR | 4934 s | 4927 s (FAIL) | 3845 s (FAIL) |
| SR | 14600 s | 14617 s | 14614 s |
| SIR | 14378 s | 14049 s | 6966 s |

Per gate, against candidate 1 only (candidate 2's per-gate logs were not kept):

| Cell | Candidate 1 | Candidate 3 |
| --- | --- | --- |
| `d3-efs-load`, file I/O operations completed in the gate: Q3R / Q6R / Q9R | 44817 / 44759 / 44011 | 28949 / 27829 / 27542 |
| `d3-efs-load`, `.efs` queries answered | 20289 / 20256 / 20565 | 12239 / 11595 / 11440 |
| `d3-efs-load`, query p99 | 0.133 / 0.112 / 0.111 s | 0.443 / 0.192 / 0.181 s |
| `d3-efs-load`, gate time | 519 / 516 / 516 s | 455 / 509 / 510 s |
| `e4-scale` gate time (6000 / 12000 / 18000 small files) | 78 / 110 / 139 s | 102 / 188 / 286 s |
| `d4-progress` gate time | 968 / 981 / 982 s | 994 / 1421 / 1162 s |
| `leader-placement`: share of 600 s with all leaders on one member | 0 / 0 / 0 % | 100 / 100 / 0 % |

About 38 % fewer file operations in `d3-efs-load` in all three cells, and longer `e4-scale` in all three. Both are small-file, metadata-heavy work, as is the failure above; whether they share a cause was not examined. Leader placement ([K256](../k/K256.md)) differs in Q3R and Q6R, but Q9R had the same placement as candidate 1 and still did 37 % fewer operations, so placement does not account for all of it. Q6R ended 40 s under its ceiling. OR was shorter although all 82 of its planned repetitions ran; why it and SIR were shorter was not examined.

## Environment

- fcstor012 (`mlx5_0`, 10.1.223.66) and fcstor013 (10.1.223.67): AMD EPYC 7402P, 24 cores, 250 GiB RAM, kernel 5.14.0-687.39.1.el9_8, gcc, Python 3.9.25. Both idle apart from this run. fcstor014 and 015 refused the login session and were not used.
- All members and mounts of a group on one host (loopback shape on the RoCE address). Not distinct hosts. SIGKILL, not power loss.
- Stores under `/data1/02/cand3-rdma-2e855776f` (XFS), `TMPDIR=/tmp/efs-c3r`. Source and builds under `~/build/cand3-rdma-2e855776f` on the NFS home, because `~/orcd/scratch` was a dangling link on these hosts.
- Private libfuse 3.18.3 (commit `3dbcfce64ba0dd529cec7b94305662e7901a991b`, library SHA-256 `fb8365b2...`), built with the user's approval to download it.
- Binary SHA-256: `src/efsd` `8b4e678f41d0`, `src/efs-fuse` `d63a7fd3dc24`, `src/efs-mgmt` `28a3380ffe5b`, `faults/efsd` `22f5fd27e7f3`, `faults/efs-fuse` `2ef08f9a904a` (first 12 digits).
- Transport proof (`@members`): the driver judged each group's proof. `transport rdma: rdma on mlx5_0` lines: Q3R 126, Q6R 36, Q9R 45, OR 816, SIR 17, SR 42. TCP lines: none, except 34 in Q3R from the gates `k13-tickets` and `d5-expiry`, whose own clusters ran with `EFS_TRANSPORT=tcp`. No RDMA verdict in the table below rests on those two gates.

## Per row

"RDMA checks" covers only the checks in Q3R, Q6R, Q9R, OR, SR and SIR, read from the `checks` column of each attempt's `results.tsv`.

| Row | RDMA checks | Groups (host) | Checks |
| --- | --- | --- | --- |
| [K002](../k/K002.md) | PASS, remaining checks owed | Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `c5-protocol-live` |
| [K004](../k/K004.md) | PASS, remaining checks owed | Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `c5-protocol-live` |
| [K005](../k/K005.md) | PASS, remaining checks owed | OR (fcstor012) | `k05-fence-gate`, `k05-partition` |
| [K006](../k/K006.md) | PASS, remaining checks owed | OR (fcstor012) | `w130-dir-fault` |
| [K011](../k/K011.md) | PASS, remaining checks owed | Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `e1-manifest`, `e4-scale`, `posix-durability` |
| [K014](../k/K014.md) | PASS, remaining checks owed | OR (fcstor012) | `k14-torn-read` |
| [K015](../k/K015.md) | PASS, remaining checks owed | OR (fcstor012), SR (fcstor013) | `lostreply-2k`, `stepdown-8k`, `w52-20k`, SR soak |
| [K016](../k/K016.md) | PASS, remaining checks owed | Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `e1-manifest` |
| [K020](../k/K020.md) | PASS, remaining checks owed | Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `b-checks` |
| [K022](../k/K022.md) | PASS, remaining checks owed | SIR (fcstor012) | `k22-leader-admission`, `k22-snapshot-import-1gib` |
| [K029](../k/K029.md) | PASS, remaining checks owed | OR (fcstor012), SR (fcstor013) | `lostreply-2k`, `stepdown-8k`, `w52-20k`, SR soak |
| [K031](../k/K031.md) | **FAIL**: `k21-seven-clients`, see above | OR (fcstor012) | whole group |
| [K033](../k/K033.md) | PASS, remaining checks owed | Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `a13-node-addition` |
| [K034](../k/K034.md) | PASS, remaining checks owed | OR (fcstor012), Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `b6-member-down`, `e2-peer-stop-loop-keep`, `k33-payload` |
| [K035](../k/K035.md) | PASS, remaining checks owed | OR (fcstor012) | `k35-fsync-degraded` |
| [K036](../k/K036.md) | PASS, remaining checks owed | OR (fcstor012) | `k36-recovery`, `k36-segment-recovery` |
| [K037](../k/K037.md) | PASS, remaining checks owed | OR (fcstor012) | `k37-segment-rebuild` |
| [K039](../k/K039.md) | PASS, remaining checks owed | OR (fcstor012) | `k35-fsync-degraded` |
| [K041](../k/K041.md) | PASS, remaining checks owed | OR (fcstor012) | `k33-growth`, `k41-packer-placement` |
| [K042](../k/K042.md) | PASS, remaining checks owed | OR (fcstor012), Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `e2-client-stop`, `e2-peer-stop-loop-keep` |
| [K043](../k/K043.md) | PASS, remaining checks owed | OR (fcstor012), SR (fcstor013) | `k43-rdma-variant`, SR soak |
| [K044](../k/K044.md) | PASS, remaining checks owed | Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `a13-node-addition` |
| [K048](../k/K048.md) | PASS, remaining checks owed | OR (fcstor012) | `ao-readdir-live`, `ao-readdir-posix`, `w130-dir-fault` |
| [K050](../k/K050.md) | PASS, remaining checks owed | OR (fcstor012) | `ao-readdir-live`, `dir-ops-busy`, `dir-ops-core` |
| [K108](../k/K108.md) | PASS, remaining checks owed | SIR (fcstor012) | `k22-snapshot-import-1gib` |
| [K109](../k/K109.md) | PASS, remaining checks owed | SIR (fcstor012) | `k22-snapshot-import-1gib` |
| [K112](../k/K112.md) | PASS, remaining checks owed | OR (fcstor012) | `e2-peer-stop-loop-keep` |
| [K113](../k/K113.md) | PASS, remaining checks owed | SIR (fcstor012) | `k22-snapshot-import-1gib` |
| [K146](../k/K146.md) | PASS, remaining checks owed | OR (fcstor012) | `k05-fence-gate` |
| [K147](../k/K147.md) | PASS, remaining checks owed | Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `d4-progress` |
| [K169](../k/K169.md) | PASS, remaining checks owed | Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `d3-efs-load` |
| [K173](../k/K173.md) | PASS, remaining checks owed | Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `d4-progress` |
| [K178](../k/K178.md) | PASS, remaining checks owed | Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `identity`, `soak` |
| [K197](../k/K197.md) | PASS, remaining checks owed | Q3R (fcstor012), Q6R (fcstor012), Q9R (fcstor012) | `identity`, `soak` |

## SC over RDMA (extra data, not owed)

On fcstor013, ten times each:

- `python3 tests/test_k38_shared_chunk_pressure.py --clients 2` with `EFS_TRANSPORT=rdma`: **rc 1 ten of ten**, `no client ran under dcache pressure` (32 to 40 s each). Writers had no error and both mounts read back correctly; the remount and replica comparison that follow were not reached. The host has 250 GiB RAM.
- The same with `--no-pressure-check`: rc 0 ten of ten (34 to 41 s). This drops the condition the test exists to create, so it is not a PASS for SC.

## Repeat it

On each host, with the tree from `git archive 2e855776f0988995a1632c77a146cb250e3d9fcc` unpacked into `$D/src` and again into `$D/faults`:

```bash
S=2e855776f0988995a1632c77a146cb250e3d9fcc; D=$HOME/build/cand3-rdma-2e855776f
ID="EFS_GIT_ID=$S EFS_GIT_DESCRIBE=$S EFS_GIT_BRANCH=devel"
CLIENTS="tests/faults/symlink-replay-client tests/faults/flock-client tests/faults/mapttl-client tests/faults/fullwait-client"
(cd $D/src && make libfuse && make -j16 $ID all efsd tests/faults/efsd $CLIENTS)
mkdir -p $D/faults/deps && ln -s ../../src/deps/libfuse $D/faults/deps/libfuse
(cd $D/faults && make -j16 $ID EFS_FAULTS=1 efsd efs-fuse efs-mgmt tests/faults/efsd $CLIENTS)
```

`R` is an existing run directory on the host's data volume; check it is mounted and writable first. `IP` is the host's `mlx5_0` address.

```bash
R=/data1/02/cand3-rdma-2e855776f; export PATH=$HOME/bin:$PATH EFS_STORE_ROOT=$R/stores TMPDIR=/tmp/efs-c3r; mkdir -p $TMPDIR $EFS_STORE_ROOT
cd $D/src
# fcstor012
python3 scripts/candidate_run.py --sha $S --src $D/src --faults $D/faults --dir $R/a012b --transport rdma --rdma-dev mlx5_0 --rdma-ip 10.1.223.66 --groups Q6R,Q3R,Q9R,OR,SIR --skip SR
# fcstor013
python3 scripts/candidate_run.py --sha $S --src $D/src --faults $D/faults --dir $R/sr013b --transport rdma --rdma-dev mlx5_0 --rdma-ip 10.1.223.67 --groups SR --skip Q6R,Q3R,Q9R,OR,SIR
```

`--groups` selects rows and runs every group those rows need, so `--skip` is what keeps an attempt to its own groups. The first launch lacked it; both attempts (`a012`, `sr013`) were stopped within minutes and are not part of any verdict.

The failing test alone, about 100 s a run:

```bash
cd $D/faults && EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0 python3 scripts/evidence/k21/seven_clients.py --work $R/k21-1 --rdma-dev mlx5_0 --rdma-ip $IP
```

Combine, from a checkout at the candidate:

```bash
python3 scripts/candidate_run.py --combine <a012b> <sr013b> --incomplete-ok
```

Cleanup: `~/bin/edelete --force --delete $R`, then the same for `$TMPDIR` and `$D`.

## Retained evidence

Under `/Users/mike/efs-artifacts/candidate-2e855776f-rdma/` on the Mac: the two attempt directories `a012b` and `sr013b` as the driver sealed them (they combine with the TCP attempts), `combined.txt`, the soak's `result.json`, and the logs of reruns 3 and 4. Kept while the OR failure is open.

| File | SHA-256 |
| --- | --- |
| `a012b/SHA256SUMS` | `9040bbda63c493c82541e7b9a073527601fd99c6fe45099fbe42062e7f460e2a` |
| `sr013b/SHA256SUMS` | `c6c71977018294b274e455d403ba3fe9569bfe478cb522aaa8c60875927e15f7` |
| `f013.tar.gz` (rerun verdicts, test results) | `e073771d3549848fc0acd081b198fd62e2657b70e0c02c649ea0e1896e224471` |
| `f013-k21-logs.tar.gz` (member and client logs) | `a802522d93e78c2f330a717cd806f8a12e0cd287df7a074b763b046b5119eceb` |

## Not checked

- The TCP half of every row, and the unit groups (G).
- Which system call stalled in the OR failure; whether it happens over TCP on this host; whether it happens on devel after `2e855776f`.
- Whether the speed differences come from the host or the code. No candidate ran on both hosts.
- Distinct hosts, power loss, and a 12 h memory trend.
