# K018: fold/reclaim gate without ior, step 1 (feasibility and commands)

Verdict: **NOTRUN**. Step 1 only: no cluster, no load, no gate. **No existing
writer can drive this gate**; the hosts and the other commands look feasible.

- Item: [K018](../k/K018.md); ior deferred by [D122](../decisions.md).
- Drafts, never run on a cluster:
  [`rdma_gate.sh`](../../../scripts/evidence/k018/rdma_gate.sh) (all steps; `load`
  refuses) and [`k018_check.py`](../../../scripts/evidence/k018/k018_check.py)
  (cold verify, member store scan).

## (a) Load: nothing existing fits

Needed: per-file length and SHA-256 manifest; whole- and partial-chunk
overwrites; truncate down and up; unlink; two mounts of an external cluster, so
spans fold.

| writer | manifest | partial overwrite | truncate | unlink | external mounts |
|---|---|---|---|---|---|
| `scripts/soak.py` | SHA-256 | no | down only | no | no, its own loopback cluster |
| `scripts/soak/workload.py` | none kept, every transaction is deleted | yes | yes | yes | yes |
| `tests/live/gate_k28_workload.py` | SHA-256, no length or deletions | no | no | no | yes |
| `tests/posix/posix_persist.py` | none, fixed fixtures | a few files | a few files | no | yes |
| `tests/live/gc_reclamation.py` | per case | yes, two-peer fold loop | yes | yes | no, its own single-host cluster |
| `scripts/evidence/k18/ior_hard.py` | ior | | | | ior, deferred |

**Missing:** a writer for mounts it is given that does all of the above and
writes `F path length sha256` / `D path` lines. The smallest candidate is the
two-peer adjacent-write loop of `gc_reclamation.py` plus
`gate_k28_workload.py`'s manifest; not written, awaiting a ruling.

## Counters

- Reclaim, per member: `efs-mgmt gc-status` `removed_fragments`,
  `reclaimed_payload_bytes`; error fields `delete_errors`, `mismatches`,
  `sweep_errors`, `reap_errors`, `ack_errors`, `scan_errors`, `missing_exports`.
- **Folds: no counter exists, on members or in the client.** A fold shows only
  in `efs-mgmt raft-getchunks <ino>` (`base_gen` changes, `spans` drops), which
  is what `gc_reclamation.py --fold-audit` samples. So "folds done above zero on
  every member" cannot be checked as worded: chunk metadata is replicated per
  group, not counted per member. Proposed: the writer samples `raft-getchunks`
  on its shared chunks and requires at least one observed fold. (The client
  trace line `merge-fold` is a cache merge, not this fold.)
- "hardscan": `tests/tools/hardscan.c` verifies only ior's pattern. The draft
  `scan` step instead reuses `scripts/b_checks.py` (row checks, each fragment on
  its row's member and no other) and adds "no data fragment that no live row
  names".

## (b) Hosts

One read-only look per host (`/sys/class/infiniband`, `ip`), Dec 13; no traffic.

| hosts | RDMA device | IPoIB | libfuse 3.18.3, 14 slots | tracker role |
|---|---|---|---|---|
| fcstor003-006 | `mlx5_2` InfiniBand 200 Gb/s ACTIVE (`mlx5_core`, hardware) | 172.16.223.57-60/16 | yes | member or client (D117) |
| fcstor012-013 | the same | 172.16.223.66-67/16 | yes | server only |

`mlx5_0` is also ACTIVE on each (Ethernet, 25 Gb/s). All six share one IPoIB
subnet with active ports, so three members and a fourth-host client **should**
reach each other over InfiniBand; only a run proves it (the script requires every
daemon's `transport rdma: rdma on mlx5_2` line).

Qualifying set: members fcstor012, fcstor013 and one of 003-006; client another
of 003-006. Not fcstor011 (stale mounts). **Not free at the look:** fcstor003-006
and 011-013 were all held by the RDMA rows harness smoke session ("a few
minutes"). These are candidate 4's lanes A-D: release before the cut.

## (c) Commands

```bash
scripts/evidence/k018/rdma_gate.sh <commit> <run> build start mount load counters cold scan stop
```

Run it twice with two run names. `M3=`, `CL=`, `SLOT=` choose the third member,
client and `/data1/NN` slot.

| step | does |
|---|---|
| build | `scripts/efs-build.sh`, private libfuse 3.18.3 |
| start | three `efsd` on the IPoIB addresses, port 19500, `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2`, store `/data1/NN/k018-<run>`, quota 64G |
| mount | two mounts on the client under `/tmp/efs/mounts/<run>/` |
| load | **refuses (exit 3)** |
| counters | the reclaim fields above, above zero and error free on each member |
| cold | unmount, wait until both GC groups are sampled with nothing pending, stop all members by pid, restart, mount fresh, `verify` every manifest name (length, SHA-256, ENOENT) |
| scan | wait idle, inventory each member's store to the shared home, compare with `raft-getchunks` |
| stop | unmount, stop, `edelete` the three store directories |

Pass: `findings=0` from `verify` and `scan`, reclaim counters as above, at least
one observed fold, no errno to the writer (it exits non-zero), two runs.

## Not checked, and open

- Run on a host: nothing. Self-checked here: shell and Python syntax, and
  `verify` on a local directory (a changed byte and a surviving deleted name are
  both reported). `scan`, and every remote command, are untried.
- Used space back to live data: the step prints `efs-mgmt status` and `df`; no
  automatic bound. Proposed bound: 1.5 x live bytes plus 2%, as `b_checks.py` B5.
- `scan` assumes node ids 1, 2, 3 in start order and a cluster holding only this
  load; packed segments are checked for placement, not for leftovers.
