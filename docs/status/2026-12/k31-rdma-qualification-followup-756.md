# K31 qualification follow-up

Fable's three checks in [#756, reply 5124](http://127.0.0.1:8765/ui/board/756)
follow the [hardware run](k31-rdma-qualification-756.md). The earlier evidence
page and its ORCD run directories are retained.

## Budget and outer deadline

Eight overlapping copies passed on the original hardware fixture. The slowest
cell command took 0.2202 s. The usual 1.25× margin gives 0.2753 s, rounded
up to the 5 s floor. The cell budget is 5 s. The gate's outer deadline is
also 5 s and starts before its live identity probes. Those probes therefore
consume part of the command's available time. The previously observed full
gate time was 0.515 s, including the identity probes. The new outer deadline
is below the 30 s no-progress bound. The missing-HCA check with this deadline
returned suite exit 3 and `NOTRUN: no active hardware RDMA device no_such_hca`.

The driver regression checks that every registered gate occurs in the union
of the topologies' `gates` and `rdma_gates` lists. It also checks that the
5-member TCP plan runs its entire declared list and that K31 is RDMA-only
in the 3-, 6- and 9-member topologies.

## Observed RDMA data connections

The retained hardware-run client logs identify established segmented-v1 data
connections on both forked clients. The lines were emitted when the transport
came up, before the successful POSIX probe.

```text
mount-a.log: 2026-12-23T15:58:01.002Z efs: RDMA transport up segmented-v1 on mlx5_2 qpn=20435 physical=86016 logical=134217728 peer-receives=4 messages=4
mount-b.log: 2026-12-23T15:58:01.050Z efs: RDMA transport up segmented-v1 on mlx5_2 qpn=20436 physical=86016 logical=134217728 peer-receives=4 messages=4
```

Those logs remain under
`/home/erbmi1/orcd/scratch/efs/k31-756-01a2a398`. The data connection proof
and hardware PASS are from the original run on devel
`dd1d97565902a5c2ad099ac0804ff68da6b45a56`. This follow-up does not
repeat the hardware run under the shorter deadline.

## Complete Linux regressions

On `fcstor003`, RHEL 9.8, Linux `5.14.0-687.39.1.el9_8.x86_64`, Python
3.9.25, the private screen ran both test entry points to completion
against the parent branch archive with these two follow-up code edits overlaid.

| Regression | Result |
| --- | --- |
| `tests/test_qualify_driver.py`, full default invocation | PASS, exit 0. Reached the `_node start/stop PASS` footer, including Linux process identity and all matrix assertions. |
| `tests/test_make_test_recipe.py`, full default invocation | PASS, exit 0. Checked 1,202 test commands, 113 unit binaries, the Python inventory, 318 budget rows and 37 fault-linked harnesses. The inventory reported one pre-existing fault-build exclusion with a reason. |

The driver was launched as
`python3 "$run/retain-driver.py" tests/test_qualify_driver.py` to suppress
its automatic scratch-tree cleanup. The wrapper leaves the test assertions
and deliberately exercised fixture file mutations in place. The recipe was
launched as `python3 tests/test_make_test_recipe.py`. The screen exited 0 and
the tracker released the host.

The screen log, run script, retention wrapper, `driver.log`, `recipe.log`,
exit receipts and private fixture tree remain under
`/home/erbmi1/orcd/scratch/efs/k31-756-followup-01a2a398`.
