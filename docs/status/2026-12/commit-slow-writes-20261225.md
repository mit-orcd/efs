# The commit-slow writes: long stretches of unbatched PUT admissions (Dec 25)

**Verdict.** The extra commits are PUT ticket admissions sent one per entry, in long unbroken stretches, not half-size
batches and not additional records (2,048 tickets per group per 512 MiB write, slow and fast alike). Forcing **every**
admission to go alone **does not slow the write** (1.01, rule 0.9), so the extra entries are not what makes those writes
slow. **Neither the cause of the slowness nor of the stretches is named.** Measurement only; no repair.

**1. Extra entries** (kept raft logs of the C3 runs, member 1; `scripts/evidence/commit-slow/singles.py` and
`scripts/evidence/commit-slow/stretches.py`, run dir `/data1/02/c3m004-e9560c64`). Single `PUT_TICKET_ADMIT` (tag 39)
per group: **539 to 947** where the group went over 900 entries, 119 to 197 in fast groups looked at. Longest unbroken
stretch: **107 to 716** against 21 to 51. Each of those longest ones holds only chunks of the **first 256 MiB** (index under
1,938 of 4,096), not in file order. Settle, session and transaction entries do not change.

**2. What decides the batch** (client, devel `99b14b1145ca`, `src/client/put_ticket_owner.c`): `:533` `if (n >= 2)`, a
lone ticket is sent outside the sender role, so nothing queues behind it; `:515`, the sender waits for its running
cohort at most `EFS_PUT_ADMIT_LINGER_US` (1000 us, `client_internal.h:547`). These produce the ordinary lone
admissions (`hold` below removes most). **They are not shown to make the long stretches:** no switch run of devel had
one group over 900. Not looked at: which PUT-job paths in `write.c` bring tickets one at a time (the `batch == 1`
inline loop, `reclaim_take`, the flush pipe).

**3. Switch runs** (`scripts/evidence/commit-slow/switch.patch`: `EFS_SW_ADMIT=single` never batches, `hold` keeps the
sender role while a lone ticket is sent). Rule, committed before the first run (`5b1bc71dd48b`): named if (a) every
`single` run is over 900 entries in both groups, (b) no `hold` run is over 200 single admits in a group, (c) `single`
median rate at most 0.9 of `hold`. (a) and (b) held, (c) did not.

| 5 runs each | median write MiB/s | entries per group | single admits per group |
|---|---:|---|---|
| devel (unset) | 406 | 537 to 752 | 92 to 350 |
| `single` | 413 | 2,241 to 2,302 | 2,048 |
| `hold` | 410 | 456 to 540 | 19 to 36 |

`single` also skips the linger wait: it prices the extra entries, not waiting up to 1 ms and then sending alone.

devel `99b14b1145ca` + the patch, libfuse 3.18.3 (`efsd` `6125274af6ffcc21`, `efs-fuse` `adddb155d3656afc`), fcstor004
held alone, three members on one host, `/data1/02`, one mount, RDMA, aged 60 s. Run:
`scripts/evidence/commit-slow/run.sh RUN_DIR TREE`, with `scripts/evidence/commit-slow/rate.py`
(`tests/bench_c3_rate_switch.py` at `db268668c639`) and `singles.py` copied to `RUN_DIR`. Logs
`/data1/02/cs004-e9560c64/`. Load average 1.68 at the start, 3.43 at the end; not explained (the two C3 series run
with `RATE_LEAD1=1` ended at 2.32 and 3.43, the one without at 0.11).
