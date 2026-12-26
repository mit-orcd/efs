# The commit-slow writes: PUT admissions sent one at a time (Dec 25)

**Verdict:** the extra commits are PUT ticket admissions sent one by one, the same records in smaller batches. Forcing that
**does not make the write slower** (single/hold median ratio 1.01; rule: 0.9). So the "commit-slow mode" is a mark
that travels with the slow runs, **not their cause**, which is **not named**. Measurement only; no repair.

## The extra entries (kept raft logs of the C3 runs, member 1; `scripts/evidence/commit-slow/singles.py /data1/02/c3m004-e9560c64 <run>...`)

Each 512 MiB write admits 2,048 tickets per group, in slow and fast runs alike. In a group over 900 entries, 539 to 947
of them went as single `PUT_TICKET_ADMIT` entries (tag 39); in groups of fast runs looked at, 119 to 197. Settle
batches, sessions and transaction entries do not change in number. Looked at: `fk1-kill`, `fk1-ctl`, `fk4-kill`,
`fk10-kill`, `pair1-basep`, `pair2-basep`, `pair12-basep`. The member's side does not decide this.

## What sends one alone (devel `99b14b1145ca`, `src/client/put_ticket_owner.c`)

- `:533` `if (n >= 2)`: a sender holding one ticket gives up the sender role and sends it outside the group commit, so
  nothing queues behind it.
- `:515` and `client_internal.h:547`: before taking the queue the sender waits for its own running cohort, at most
  `EFS_PUT_ADMIT_LINGER_US` = 1000 us; a ticket arriving later, or from a job with no cohort, can find itself alone.

## Switch runs: 1.01, so (a) and (b) hold and (c) does not

| `EFS_SW_ADMIT` | runs | median write MiB/s | entries per group | single admits per group |
|---|---:|---:|---|---|
| devel (unset) | 5 | 406 | 537 to 752 | 92 to 350 |
| single | 5 | 413 | 2241 to 2302 | 2048 to 2048 |
| hold | 5 | 410 | 456 to 540 | 19 to 36 |

`single` also skips the linger wait, so this says the extra **entries** cost nothing here, not that lingering alone for
up to 1 ms and then sending alone costs nothing. No devel run was slow (0 of 5). Not looked at: whether slowness spreads
the tickets out and so causes the singles.

devel `99b14b1145ca` + `scripts/evidence/commit-slow/switch.patch`, built with libfuse 3.18.3 (`efsd` `6125274af6ffcc21`,
`efs-fuse` `adddb155d3656afc`), three members on one host, `/data1/02`, one mount, RDMA. Run: `scripts/evidence/commit-slow/run.sh RUN_DIR TREE`, with
`scripts/evidence/commit-slow/rate.py` and `scripts/evidence/commit-slow/singles.py` copied to `RUN_DIR`. Logs `/data1/02/cs004-e9560c64/`.

## Rule for the switch runs, written before the first one

Candidate: `admit_batched` (`src/client/put_ticket_owner.c`) sends a lone ticket outside the sender role, so later
tickets find nobody in flight to queue behind and go alone too. Switch (`scripts/evidence/commit-slow/switch.patch`,
measurement only): `EFS_SW_ADMIT=single` never batches; `hold` keeps the sender role while a lone ticket is sent; unset
is devel. 5 runs each, one binary, aged 60 s, fcstor004 held alone, 512 MiB write+`fsync`.
**Named** if (a) every `single` run has over 900 entries in both groups, (b) no `hold` run has over 200 single
admissions in a group, and (c) the `single` median rate is at most 0.9 of the `hold` median. (a) and (b) without (c): the
extra commits come from here but are not what makes the write slow.
