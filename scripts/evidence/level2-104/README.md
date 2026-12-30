# Run scripts of the 1.0.4 level 2 run

Result: [level2-104-20261230.md](../../../docs/status/2026-12/level2-104-20261230.md). As run; host paths and the run tag `c60d` are written in. Send the source first (`send-src.sh S`), take the host at the tracker, and use new run directories (the scripts refuse existing ones and remove nothing).

| Step | Command |
|---|---|
| p1 (fstor007) | `GATE_RELEASE=S scripts/evidence/gate101/p1.sh S fstor007` |
| Row lists | `gen.py DIR` writes [A.list](A.list) and [C.list](C.list) from the by-hand page; on the host: `host.sh S A` (fcstor003) or `host.sh S C` (fcstor005) with [rows.sh](rows.sh) and the list in the run directory |
| K589 cuts | [A2.list](A2.list) through `rows.sh` in the A tree |
| p1b, p1c items, K629 (fstor007, after p1) | [p1x.sh](p1x.sh) `S`, then `tests/test_efs_build.py` once in a clone checked out at S's tree |
| POSIX suites | [posix.sh](posix.sh) `S tcp\|rdma RUNDIR MOUNTROOT [mlx5_2 IP]` |
| K208 control (not run; needs both sources sent) | [k208_control.py](k208_control.py) on fstor007 |

The generator is [gen.py](gen.py), the host driver [host.sh](host.sh).
