# Three live gate steps over TCP and RDMA on the 1.0.2 base, December 28, 2026

**Verdict.** The two `-rdma` steps PASS. `fragment-integrity` stays TCP only and prints NOTRUN when RDMA is asked for
(tech lead's ruling: its probes send their PUTs over its own TCP sockets, so its load is never on RDMA). On
`claude/102-decided` `512c946f8be4`, which has this branch merged in, one TCP `d5-expiry` step FAILED once at 3 members
in cluster formation; open as K629, not reproduced on a mount. For 1.0.2's release run. Tests and scripts only.

The rounds follow, newest first. Each names its own head.

## On `claude/102-decided` `512c946f8be4` (K594 and K598 together)

**Verdict: the two `-rdma` steps PASS at 3, 4, 5, 6 and 9 members. One TCP step FAILED once at 3 members** (below).
fcstor006, `mlx5_2`, held alone, activity cluster. sha256: `efsd` `37df27e1fe71`, `efs-fuse` `ac59cb739f32`,
`tests/faults/efsd` `a9a729a96076`. Reproduce, on the held host in a screen, in this order:
`scripts/evidence/tests_transport/gate_rdma_twins.sh RUN /data1/NN src/512c946f8be4-tree 512c946f8be4`, then
`scripts/evidence/tests_transport/gate_rdma_twins_2.sh RUN /data1/NN 512c946f8be4` (same `RUN`, same build).

| Members | `k13-tickets` | `k13-tickets-rdma` | `d5-expiry` | `d5-expiry-rdma` |
|---|---|---|---|---|
| 3 | PASS | PASS | **FAIL**, then PASS 3 of 3 | PASS |
| 4 | PASS | PASS | PASS | PASS |
| 5 | PASS | PASS | PASS | PASS |
| 6 | PASS | PASS | PASS | PASS |
| 9 | PASS | PASS | PASS | PASS |

Transport lines, every passing step: `k13` 4, `d5` 5; TCP steps all `tcp`, `-rdma` steps all `rdma on mlx5_2`. The
failed step's kept daemon logs are `tcp`.

**K629** (tech lead): `efs-mgmt raft-mkfs` that meets the automatic formation is refused after 20 s for a cluster that
is formed; no file data is touched. No product change now, and no retry in `raft_form.py`. **A red of this exact kind in
the release run is named by K629 only when the seed log shows `formed:` before the refusal.** Red unit:
`python3 tests/test_k629_mkfs_formed.py` (`server_raft_host_mkfs` cut from the source over stubs).

**The failure**, `d5-expiry`, 3 members, 23:41:15:
`RuntimeError: raft-mkfs 127.0.0.1:24340 failed (rc 1): raft-mkfs rc=-29 (cluster not formed (run efs-mgmt raft-mkfs))`.
The seed logged `formed: 4 members` at 23:40:55.301, and at 23:41:15.308
`raft-host: raft-mkfs refused: the cluster is not formed; formation waits for: no formation proposal yet`. Read from the
code and these times, not reproduced: `server_raft_host_mkfs` waits 100 x 200 ms for a PROMISED member state; a request
that arrives just before `formed` is set, while automatic formation completes, never sees that state again and is refused
for a formed cluster. `tests/live/raft_form.py` retries only rc=-15. The same refusal path is in 1.0.1 (`156e831bb7bd`);
`raft_host.c` has no mkfs or formation change from `f6cfa91a19` to `512c946f8be4`. No row in `docs/status/README.md` or
`known-errors.md` matched `rc=-29`, `UNFORMED` or "cluster is not formed" before the tech lead named it K629. The step failed before any file was written.
**Kept for this open finding**, on fcstor006: `/data1/12/de42r2/n3/o/gates/d5-expiry/` (seed log
`harness/r1/gc-f7hnp8fp/n1.log`).

**Matrix at 6 and 9 members** (tech lead's ruling, after these runs): `k13-tickets-rdma` and `d5-expiry-rdma` are in
`skip` of `loopback-6` and `-9`, like their TCP twins, which run once in `loopback-3`. The shapes were run here once.
`loopback-4` is unchanged and lists no `k13` step. Here the TCP steps at 6 and 9 were forced with `--skip soak`; the run scripts now pass it on every size.

Checked at `7239ac8766c9` on fcstor006 (Python 3.9, no daemons): `test_qualify_driver`, `test_candidate_run`,
`test_fixture_interrupt` and `test_make_test_recipe` pass; `test_k629_mkfs_formed` is red (rc 1), and passed on the Mac
with a one-line trial fix that is not committed. Also left there: `/data1/12/de42ck`, `/tmp/efs/runs/de42ck`.

Left on fcstor006: `/data1/12/de42r2`, `/tmp/efs/runs/de42r2`, `/tmp/efs/logs/de42r2`, `/tmp/efs/mounts/de42r2`. No `de42r2` process or mount after the runs.

## With `f902fc764b` merged: `54aea6db62`

fcstor003, `mlx5_2`, held shared. sha256: `efsd` `1e0412d4cb94`, `efs-fuse` `1728e6252201`, `tests/faults/efsd`
`c747e5a9e9e2`. Reproduce: `scripts/evidence/tests_transport/gate_rdma_shapes.sh RUN /data1/NN TREE_REF COMMIT12`.

| Loopback cell, `--rdma-dev mlx5_2` | `k13-tickets-rdma` | `d5-expiry-rdma` |
|---|---|---|
| 4 members | PASS, 24 s | PASS, 130 s |
| 5 members | PASS, 27 s | PASS, 122 s |
| 6 members | PASS, 24 s | PASS, 127 s |
| 9 members | PASS, 28 s | PASS, 134 s |

Each `k13` step prints 4 lines and each `d5` step 5, all `rdma on mlx5_2`; `cell_unshown` shows every one. Both steps
start their own clusters (3 and 4 members), so the cell's size changes only the shared cluster beside them. The 4 member
matrix entry lists `d5-expiry` only; `k13-tickets-rdma` was selected by name there.

In the same run: `test_qualify_driver.py`, `test_candidate_run.py` (whole tree) and `test_fixture_interrupt.py` pass under
3.9; `fragment-integrity` passes as its TCP step (6 tcp lines) and prints NOTRUN under `rdma`; `docs-check` passes on the
Mac. The 13 lock cells and the breaks were not rerun on this merge.

## Before the ruling and the merge: `01224d3e6c5d`

The run below is on the base `f6cfa91a19` and had the `fragment-integrity-rdma` step, since removed.

- Run: commit `01224d3e6c5d` (binaries carry it), fcstor003, `mlx5_2`, held shared, one three-member loopback cell with
  `--rdma-dev`. sha256: `efsd` `cd986d27b358`, `efs-fuse` `60da35e9caf5`, `tests/faults/efsd` `59794a87ef59`.
- Reproduce: `scripts/evidence/tests_transport/gate_rdma_steps.sh RUN /data1/NN TREE_REF COMMIT12`; the lock cells:
  `scripts/evidence/tests_transport/locks.sh RUN /data1/NN TREE_REF`.

| Step | Verdict, seconds | Transport lines in the step's log | `candidate_run.cell_unshown` |
|---|---|---|---|
| `k13-tickets` | PASS, 23 | 4 tcp | the gate runs on tcp |
| `k13-tickets-rdma` | PASS, 26 | 4 `rdma on mlx5_2` | shown |
| `fragment-integrity` | PASS, 11 | 6 tcp | the gate runs on tcp |
| `fragment-integrity-rdma` | PASS, 10 | 6 `rdma on mlx5_2`, members only | shown |
| `d5-expiry` | PASS, 133 | 5 tcp | the gate runs on tcp |
| `d5-expiry-rdma` | PASS, 132 | 5 `rdma on mlx5_2` | shown |

`identity` and `topology` passed in the same run.

**Nothing set** (the three scripts run directly, `d5` with `--no-posix`): all exit 0, members and mounts tcp.
`fragment`'s two cluster-founding commands print `auto`, as before this change (`ticket_put.py` gives them no environment).

**The 13 lock cells on this tree** (`locks.sh`): all exit 0 unset and with `rdma`; 68 lines each, all tcp and all
`rdma on mlx5_2`; `test_k21` forced to TCP exits 1.

**Breaks** (`EFS_TRANSPORT=rdma`, one copy of each script forced to TCP): `k13`, `fragment` and `expiry` each exit 1 with
`rdma asked, not shown:` naming their members (and mounts).

**Found by the first run** (`b83c447fadbd`, `d5-expiry-rdma` FAIL in 5 s): `gc_reclamation.py`'s expiry path asserted
`EFS_TRANSPORT=tcp` in every process, besides its `--transport tcp` assertion. Both removed.

**`test_candidate_run.py` under Python 3.9.** Its two earlier failures (`test_docs_check_plan`: `RuntimeError: generator
raised StopIteration`; `test_tree`: `AssertionError: Lists differ: ['K001: plan line for a row with no file', …`) came
from a copy of the tree without `docs/`. With the whole tree it passes here, as do `test_qualify_driver.py`,
`test_namespace_fixture.py` and `test_fixture_interrupt.py`. Nothing to repair.

**Not run:** the whole gate.

**For the release run.** An RDMA cell gains two steps, about 160 s (the `Q3R` row's 5,700 s against a 5,284 s dry run).
`gate_count_qualify` counts what is selected, so no number changes. `gate101/common.sh`'s "on tcp, no RDMA mode" text is
now wrong for `k13-tickets` and `d5-expiry`. `GATE_DEEPEST` guards `k269-getattr-reuse/run`; `k13-tickets-rdma/run/tmp`
(a mount) is 2 bytes deeper.

**Left on fcstor003:** under `/data1/12`: `de42tp`, `de42tp2`, `de42tp3`, `de42tl`, `de42sh`; under `/tmp/efs/runs`,
`/tmp/efs/logs` and `/tmp/efs/mounts`: the same names. Nothing mounted or running.
