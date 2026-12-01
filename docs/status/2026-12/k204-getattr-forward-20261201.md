# K204 item 2: a forwarded GETATTR outlasts the mount's 8 s while a member is stopped (Dec 1)

Row: [K204](../k/K204.md). Facts page of the case recorded in
[section 2 of the Nov 30 halted-member page](../2026-11/k106-k202-k205-halted-member-calls-20261130.md). Release gate:
NOTRUN (no change under `src/`).
**Verdict: reproduced on devel, 1 of 20; not reproduced on the tree with the 2 s dial bound, 0 of 20, which is not
evidence that the bound ends it (the wait is not a dial). `ftruncate()` returned -1 `EBUSY` after 8.00 s; POSIX has no
`EBUSY` for it, the file was not changed by that call. The wait is a forward to the stopped member that ends at the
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

## What this says about the dial bound

The wait above is a forward on an existing connection to a member that does not answer. It ends at the heartbeat mark,
not at a connect bound, so the 2 s dial bound does not touch it; 0 of 20 on that tree is chance at a rate of 1 in 20 (the
two counts do not differ). It is the same detection wait as the `fsync()` page, here against the mount's 8 s: for
`ftruncate()` the mark (about 10.2 s after the stop) is later than the budget (9 s after the stop), so the mount gives
up first and the application sees `EBUSY`. A fix would not shorten detection: it would make the forwarding member answer
the mount inside the mount's remaining budget (a retriable refusal by the budget instead of waiting for the mark), which
changes the forward path owned by K205; not built here.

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
`~/efs-artifacts/k204-f2b-20261201/` (`SHA256SUMS` sha256 `bf993aa414c070743f97b9e24f1e1d120830b08dcd146d03438a04f512f347fc`); run tree deleted.

## Limits

TCP, one host, six members, `SIGSTOP`. 20 runs per cell: the 1 in 20 is a rate with wide bounds; whether the bound
changes it is not shown. Only the first call after the stop was timed against the 8 s. RDMA not run.
