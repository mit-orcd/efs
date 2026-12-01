# K204 item 2: a forwarded GETATTR outlasts the mount's 8 s while a member is stopped (Dec 1)

Row: [K204](../k/K204.md). Facts page of the case recorded in
[section 2 of the Nov 30 halted-member page](../2026-11/k106-k202-k205-halted-member-calls-20261130.md). Release gate:
NOTRUN (no change under `src/`).
**Verdict: FAIL, still open after the dial bound. `ftruncate()` returned -1 `EBUSY` after 8.00 s in 1 of 20 runs on
devel `9305a129f` and in 2 of 100 on devel `8b6744d0a`, which carries K106's 2 s dial bound. POSIX has no `EBUSY` for
`ftruncate()`; the file was not changed by those calls. The wait is a forward to the stopped member that ends at the
forwarding member's heartbeat mark, 1.2 s after the mount's budget.**

## In operator terms

Six members, one stopped with `SIGSTOP` (the member that leads metadata group 2; connections stay open, nothing is
answered). A mount calls `ftruncate()` of a 4 MiB file to 1 MiB + 100 B, 1 s after the stop. POSIX expects 0 and the file
cut. 19 of 20 calls returned 0 after 6.05 to 6.06 s. One returned -1 `EBUSY` after 8.00 s.

## What the one call waited on

`scripts/evidence/halted-member/ftruncate_dist.py` over both run directories; run `tcp-6-O2-8` on the devel tree.

| time after the stop | event |
| --- | --- |
| +1.0 s | `ftruncate()` begins: the mount sends its attribute read (`GETATTR`, type 47) to member 1, which is running |
| +1.0 to +9.0 s | member 1 forwards it to member 2 (stopped) as leader of group 0 and waits; the mount waits on member 1, whose connection is alive, so the mount's own 1 s silence bound and 5 s exchange bound (the cuts that end the other 19 runs at 6.05 s) do not fire |
| +9.0 s | the mount's 8 s budget ends: `inode-rpc: retry-stop type=47 attempts=1 reason=deadline elapsed_ms=8001`; `ftruncate()` returns -1 `EBUSY` |
| +10.2 s | member 1 marks member 2 down (`raft-host: forward-cut rpc=47 ... why=mark`) and would have retried another member; the call is already over |

No truncate was sent, so nothing was cut. In the one other run read (`tcp-6-O2-1`) the mount sent the same `GETATTR` to the stopped
member itself, cut it at 6 s and retried a running member.

## Distribution (fcstor011, TCP, six members, 20 runs per cell, first call after the stop)

| tree | cell | min / median / 9th decile / max (s) | 8 s or more | errno |
| --- | --- | --- | --- | --- |
| devel `9305a129f` | 6:O2 | 6.05 / 6.06 / 6.06 / 8.00 | 1 | `EBUSY` 1 |
| devel `9305a129f` | 6:I2 | 6.05 / 6.06 / 6.06 / 6.06 | 0 | none |
| devel `9305a129f` | 6:N2 | 6.05 / 6.06 / 6.06 / 6.06 | 0 | none |
| dial bound `7f5906392` | 6:O2 | 6.05 / 6.06 / 6.06 / 6.06 | 0 | none |
| dial bound `7f5906392` | 6:I2 | 6.05 / 6.06 / 6.06 / 6.06 | 0 | none |
| dial bound `7f5906392` | 6:N2 | 2.00 / 6.06 / 6.06 / 6.06 | 0 | none |

The second call, 20 s after the stop, is in the result files and was not tabulated. The two trees ran at
the same time on disjoint ports. `7f5906392` and K106's later head `5a9a0caf2` have the same `src/` (the commits between
are documents and scripts).

## The dial bound does not end it (devel `8b6744d0a`, 100 runs)

Run 53, the 6:O2 cell only, 100 runs, devel `8b6744d0a` (K106's bound landed in it; efsd
`679a5c9122fb723460360611bab42cf478d6d7457e81655e94b3480a2ae5e2b4`, efs-fuse
`5c04ec45a68b17baacf2f67ec5ccee038a5b5da5dd265e0cfd46526c8aa630d2`): min 6.05, median 6.06, 9th decile 6.06, max 8.00 s;
`EBUSY` after 7.9999 and 8.0009 s in `tcp-6-O2-47` and `tcp-6-O2-52`, the same trace as above in both: the mount's
`GETATTR` (type 47) to running member 1, `retry-stop reason=deadline elapsed_ms=8000`, and member 1's log
`forward-any rpc=47 ms=9199 rc=-1` and `forward-cut rpc=47 why=mark` at +10.2 s (9.196 s and the same in the other). So
the earlier 0 of 20 on the bound tree was chance; the wait is a receive on an open connection, which no connect bound
touches.

## What is left to fix

`ftruncate()` must return 0 (POSIX), not `EBUSY`. The forwarding member's wait (`host_inode_forward`, the receive in
`src/server/raft_host.c`) is cut only by its own heartbeat mark of the peer, about 10.2 s after the stop; the mount
stops at 9 s after the stop (1 s + 8 s). The mount's own cut for a silent peer is 1 s of silence plus a 5 s exchange
bound (the 6.05 s of the other runs), but it cannot apply it to member 1, which is alive and has answered nothing yet.
Next piece, K205's forward path (not built here, not mine): cut the forwarded wait by the same silence and exchange bounds
the mount uses, or carry the request's remaining budget, so member 1 answers a retriable refusal before the mount's 8 s
and the mount repeats on a running member; then 100 runs of this cell as the acceptance (today 2 of 100).

## Method

Trees `base` (devel `9305a129f`) and `bound` (`claude/k106-dialbound-7a67a5` `7f5906392`), each plus
`scripts/evidence/k205/trace_forward.py` and `scripts/evidence/halted-member/trace_fsync.py` log lines, built from the
base tarball plus `git diff --binary 6ede10a1e <commit>` as on the [fsync page](k204-fsync-halted-member-20261201.md).
Binaries: base efsd `6a2ccf3dd1698a6ae57a4a2fa79746fb316f8d14e11c607d6158be98009fb514`, efs-fuse
`e6511a0581cf48ef81aa101061542d3b2b64ff600e4d9716c72db6812800ef13`; bound efsd
`2489ba5207be7ca80493c85e6a182accb71c1467900dc8a83c16669bb4a546d5`, efs-fuse
`29aa326181ad29d8ad33db985f45a391969be8e5407689c21ead749f2b405df0`. Per tree:
`EFS_PUT_TICKET_DBG=1 EFS_K205_ALL_FORWARD=1 sh scripts/evidence/halted-member/run_halted.sh TREE OUT 20 "tcp:6:O2 tcp:6:I2 tcp:6:N2" ftruncate`,
then `python3 scripts/evidence/halted-member/ftruncate_dist.py OUT`. Raw logs outside Git: fcstor011
`~/efs-artifacts/k204-f2b-20261201/` (run 53: `~/efs-artifacts/k204-f2c-20261201/`, `SHA256SUMS` sha256 `f09fb17a64e7667967d3f1c6f91b5c0bc9900fcc9f0c6ed550d9124d96958f06`) (`SHA256SUMS` sha256 `bf993aa414c070743f97b9e24f1e1d120830b08dcd146d03438a04f512f347fc`); run tree deleted.

## Limits

TCP, one host, six members, `SIGSTOP`. 20 runs per cell in the first table (1 in 20); 100 runs of one cell for the rate with
the bound (2 in 100). Only the first call after the stop was timed against the 8 s. RDMA not run.
