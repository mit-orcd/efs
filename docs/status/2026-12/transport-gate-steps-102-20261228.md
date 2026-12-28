# Three live gate steps over TCP and RDMA on the 1.0.2 base, December 28, 2026

**Verdict: PASS.** `k13-tickets`, `fragment-integrity` and `d5-expiry` pass over TCP and, as new `-rdma` steps, over RDMA
in one `qualify.py` run; each script forced back to TCP fails when RDMA is asked for. For 1.0.2's release run. Branch
`claude/102d-transport` on `claude/102-decided` `f6cfa91a19`, not merged. Tests and scripts only.

- Run: commit `6e432fe86d33` (binaries carry it), fcstor003, `mlx5_2`, held shared, one three-member loopback cell with
  `--rdma-dev`. sha256: `efsd` `44d2abdddc34`, `efs-fuse` `cb31437ead02`, `tests/faults/efsd` `ecd2731acf03`.
- Reproduce: `scripts/evidence/tests_transport/gate_rdma_steps.sh RUN /data1/NN TREE_REF COMMIT12`.

| Step | Verdict, seconds | Transport lines | `candidate_run.cell_unshown` |
|---|---|---|---|
| `k13-tickets` | PASS, 26 | kept logs: tcp | the gate runs on tcp |
| `k13-tickets-rdma` | PASS, 26 | 4 printed and kept, all `rdma on mlx5_2` | shown |
| `fragment-integrity` | PASS, 10 | no member log is kept | the gate runs on tcp |
| `fragment-integrity-rdma` | PASS, 10 | 6 printed, all `rdma on mlx5_2` (members; no mount in this test) | shown |
| `d5-expiry` | PASS, 131 | kept logs: tcp | the gate runs on tcp |
| `d5-expiry-rdma` | PASS, 135 | 5 printed and kept, all `rdma on mlx5_2` | shown |

`identity` and `topology` passed in the same run. In `fragment-integrity-rdma` the hand-built probe PUTs still travel over
TCP sockets, as they are written; the daemons and the client helper run with `EFS_TRANSPORT=rdma`.

**Breaks** (`EFS_TRANSPORT=rdma`, one copy of each script forced to TCP): `k13`, `fragment` and `expiry` each exit 1 with
`rdma asked, not shown:` naming their members (and mounts).

**Found by the first run** (`b83c447fadbd`, `d5-expiry-rdma` FAIL in 5 s): `gc_reclamation.py`'s expiry path asserted
`EFS_TRANSPORT=tcp` in every process, besides its `--transport tcp` assertion. Both removed.

**`test_candidate_run.py` under Python 3.9.** Its two earlier failures (`test_docs_check_plan`: `RuntimeError: generator
raised StopIteration`; `test_tree`: `AssertionError: Lists differ: ['K001: plan line for a row with no file', …`) came
from a copy of the tree without `docs/`. With the whole tree it passes here, as do `test_qualify_driver.py`,
`test_namespace_fixture.py` and `test_fixture_interrupt.py`. Nothing to repair.

**Not run:** the whole gate; the matrix's 4, 5, 6 and 9 member topologies with the new steps.

**Left on fcstor003:** `/data1/12/de42tp`, `/data1/12/de42tp2`, `/tmp/efs/runs/de42tp`, `/tmp/efs/runs/de42tp2`,
`/tmp/efs/logs/de42tp`, `/tmp/efs/logs/de42tp2`, `/tmp/efs/mounts/de42tp`, `/tmp/efs/mounts/de42tp2`.
