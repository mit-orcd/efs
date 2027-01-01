# Retained paths after the admission comparison

**The stores remain in place.** The last two columns give the status-reported bytes per member at the end of each leg. All three members agreed. The separate mount on fcstor003 was shared with the K380 six-member TCP private reclaim journal loss and replay reservation.

| Round | Run | Build | TCP bytes | RDMA bytes |
| --- | --- | --- | ---: | ---: |
| r08 | astra2-f3-t1-r08-20261231 | astra2-f3-t1-r08-20261231-build | 12884901888 | 12884901888 |
| r09 | astra2-f3-t1-r09-20261231 | astra2-f3-t1-r09-20261231-build | 12884901888 | 12884901888 |
| r10 | astra2-f3-t1-r10-20261231 | astra2-f3-t1-r10-20261231-build | 12884901888 | 12884901888 |
| r11 | astra2-f3-t1-r11-20261231 | astra2-f3-t1-r10-20261231-build | 12884901888 | 12884901888 |
| r12 | astra2-f3-t1-r12-20261231 | astra2-f3-t1-r10-20261231-build | 12884901888 | 12884901888 |
| r13 | astra2-f3-t1-r13-20261231 | astra2-f3-t1-r10-20261231-build | 12884901888 | 12884901888 |
| r14 | astra2-f3-t1-r14-20261231 | astra2-f3-t1-r14-20261231-build | 15101001728 | 15100346368 |
| r15 | astra2-f3-t1-r15-20261231 | astra2-f3-t1-r15-20261231-build | 15100805120 | 15100805120 |

Each row names a directory below `~/orcd/scratch/efs/` for the run and its build. Per-host logs are below `RUN/HOST/`. The temporary supervisors, plan scripts and logs use the prefix `astra2-f3-rpc-09-15-20261231-` under that scratch parent. The initial round 11 launch checked for the previous directory too early and exited before starting a workload. The replacement launch waited for all previous exits. The r08–r15 labels retain the start date across UTC midnight.

The member stores are under the following prefixes plus `RUN/128-tcp-ib` or `RUN/128-rdma-pool`. No backing stores were copied into the evidence archive.

- fcstor007 uses `/data1/04/astra2-f3-20261231/`
- fcstor008 uses `/data1/05/astra2-f3-20261231/`
- fcstor005 uses `/data1/06/astra2-f3-20261231/`

The client detached `/tmp/efs/mounts/astra2-f3` on fcstor003. The driver and all three supervisors exited with status 0. The tracker confirmed no remaining holds for this session. See [builds.csv](builds.csv) for exact source IDs and binary hashes and [the report](results.md) for checks and limits.
