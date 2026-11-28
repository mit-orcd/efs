# K017 final verification writer barrier (T7)

Verdict: validation in progress. This is a harness change, not a file system behaviour.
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

Pending Linux build, full tests, and ten 150-second strict runs on efs3. No live
PASS is claimed. Coordinator retains row changes, candidate gate, and merge ownership.
No K row state change or new candidate-plan line is proposed: Hg already covers K017.
