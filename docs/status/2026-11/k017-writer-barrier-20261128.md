# K017 final verification writer barrier (T7)

Verdict: PASS for the harness change: ten of ten strict 150 s live runs on efs3.
This is a harness change, not a file system behaviour.
Source base: `56c751ff99f91c22cd50090c214b7b12043c5d7b`.

Current devel already waits for A to exit before B verifies, except with `--no-reread`.
That flag accidentally removes the barrier along with the diagnostic second read.
The harness now always passes the existing pipe and stopped-writer log to B. The
parent joins A, installs its modification log, then closes the pipe. B joins its
own workers and waits for that hand-off before its final reads. A's final pass
already joins its local writers; B only reads and deletes files.

Strict mode passes `--no-final-reread` to the workload. A mismatch still increments
`verified_bad` on its first read. No tolerance, retry, timeout increase, or sleep
was added. The existing optional diagnostic reread remains separate from ordering.

The stub-cluster regression uses a FIFO to make A's last write occur only after B
arrives at verification. It fails on devel in strict mode and passes with the fix.
It uses no timing assumptions. The full candidate test suite passes locally.

## Read interpretation

B may read any complete recognized version of a remotely rewritten file; the
harness does not assert that it is the newest version. A concurrent deletion by B
may leave A's final read missing, checked against B's deletion log afterwards.
After the writer barrier, zero-length intermediate rewrites, partial mixed versions,
old-length zero tails (K185), split reads racing modification (K186), and interior
zero blocks during rewrite (K190) are not exemptions from final verification.
The barrier removes concurrent writes from this pass; it does not fix those product
behaviours or change classification of the running readers.

## Validation

Tested source `cb5b07819abaabcb31d67929c574367a54858f14` on efs3: Fedora aarch64,
kernel 6.14.0-63, gcc 15.0.1, Python 3.13.13, TCP loopback, 3 members, 2 mounts,
6G quota per member, default buffered I/O, four writers and four modifiers on A,
B starting at 60 s, `TMPDIR=/data1/tmp`. 
Binary SHA-256:

```
54b8e50b01d896b2ac26884c7168e9c0449ef0897dce547583a35163c1945afd  efsd
f320b6a5e52e5729fd01af629625839d2e239bf7dd3b70cf32d7a37804762fd8  efs-fuse
285ffe92c45953b91dffd792dab374cb33da67d35c2a47d144b46ea38ef497ca  efs-mgmt
9f292f5c3c576e79aadd543185838bd25f45f4ba3fb6145664c2f5accc77f1af  tests/faults/efsd
```

Build with `make -j8 all` and `make -j8 efsd`, then, with an empty `--work`:

```sh
python3 scripts/evidence/k17/c1_one_host.py --work /data1/tmp/efs-t7-live-NN \
  --seconds 150 --b-delay 60 --no-reread
```

| Run | 01 | 02 | 03 | 04 | 05 | 06 | 07 | 08 | 09 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Exit code | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Wall s | 180.7 | 177.1 | 172.7 | 172.7 | 170.2 | 172.2 | 177.6 | 172.4 | 173.1 | 182.9 |
| B reads that differed while A still wrote | 8 | 9 | 16 | 13 | 14 | 12 | 5 | 16 | 10 | 8 |

In every run both clients' final pass reported `verified_bad=0`, `mismatch=0`,
`errors=0` and `unresolved=0`; no file was missing without B having deleted it,
none reappeared, and no publication stalled. In run 04 B could not save one
diagnostic copy of a differing running read (`open()` returned `ENOENT`);
the final pass was unaffected.

On the same host `make test` passed (508 s), as did the recipe, candidate-driver
and settings checks. `make docs-check` failed first because the `git archive`
tree had no Git metadata, and passed with it. TSan, ASan, cross-host, RDMA and
the one-hour Hg run were not run. Evidence is outside Git at
`/Users/mike/efs-artifacts/agent-T7-20261128/`, SHA-256 of `SHA256SUMS`
`20b2911f8ade890a6bbb1bd53d8d5b8481e9be06a17d218562ea4205931b2e2e`.

Coordinator retains row changes, candidate gate, and merge ownership.
No K row state change or new candidate-plan line is proposed: Hg already covers K017.
