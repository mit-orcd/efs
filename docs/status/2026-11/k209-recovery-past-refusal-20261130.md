# K209: recovery goes past a shard that refused its `RESOLVE` (Nov 30)

Row: [K209](../k/K209.md), from its Owed list; the cause page is [K209](k209-stuck-publication-20261130.md).
Release gate: NOTRUN. Verdict: PENDING (gate and series below not read yet).

## In POSIX terms

A decided publication is finished shard by shard (`RESOLVE`): that is what moves the staged chunk records of an
`fsync()` into the file, or drops them. Every driver that does this later (finisher, recovery scan, decision sweep,
a shrink's own pin finish) stopped at the first shard that did not answer OK. A shard that refuses for good (`STALE`,
seen mounted: `resolve sh=3019 dec=1 rc=-14`) therefore kept the shards behind it unfinished on disk for as long as
the decision lived.

## Change (`60a6bc6d5`, `src/server/raft_host.c`)

| A shard's `RESOLVE` answers | Recovery scan, sweep, shrink | Finisher |
|---|---|---|
| refused by the shard's apply (our own apply's verdict, or `STALE`) | next shard | next shard; `BUSY` is still retried in place |
| no answer: not leader, apply wait ended, forward failed, forwarded `BUSY` | that group's other shards left to a later pass; the other group still sent | `BUSY` / `NOT_PRIMARY`: retried in place as before; other codes: group left |
| any of the above | decision not retired; the first failure is returned | decision not retired |

**Narrower than "pass over every refusal":** the reply of a forwarded command carries one code, and the leader folds
its own admission refusal and apply-wait expiry into the same `BUSY` its apply can give. Only `STALE` is given by apply
and by no layer before it, so a forwarded refusal of any other kind skips its group, as no answer does. Telling them
apart needs the submit reply to say so (not built).

**What that leaves:** when the refusing shard sits in a group this member does not lead and its apply answers `BUSY`,
the later shards of that group still wait for the next pass, as before this change (the finisher retries that shard in
place, as before).

**The first [K148](../k/K148.md) gap is not in this class.** There, by the one run read (K125 group, run 4), a `REPORT`
was refused `BUSY` at the publication's apply wait while a killed member's decided transaction had not been driven at
all: the only recovery line is the 5 s scan's, `age=5.1s -> COMMIT (resolved)`, with no refused `RESOLVE`. By reading,
that wait never calls the early recovery; this change alters neither who drives a transaction nor when.

## Worst pass against the caller's budget

One `RESOLVE` without an answer costs at most the member's own apply wait (400 ms, renewed while it applies, 2 s cap)
where this member leads, or the forward's transport bound (30 s, plus a 400 ms routing window) where it does not.

| | Before | After |
|---|---|---|
| unanswered waits in one drive | 1 (it stopped there) | at most 2, one per group |
| answered rounds behind a failed shard | 0 | at most the remaining participants (`EFS_TXN_MAX_PART` 144) |
| a shrink's pin finish (up to 4 decisions, 8 s budget), unanswered waits, local 2 s cap | 4 (8 s) | 8 (16 s), only with both groups silent |
| a `REPORT`'s early recovery (up to 32 records, 3 s per leader change) | 1 per record | at most 2 per record |

A drive that today meets a silent shard first pays one wait in either version when the other group answers; what is new
is the answered rounds. The finisher's per-item end (10 s) is unchanged, but behind a refused shard it now sends later
shards, and a `BUSY` one can hold its single thread to that end while queued transactions wait.

## Tests

PENDING.

## Shrink series, before and after

Rule, written before the first run: `scripts/evidence/k204/ab_ebusy.sh` with a = `989d60c13` and b = this change,
24 pairs of `K208_GAP_S=0.3`, 150 s, 16 files (the K209 stress and the K171 session's reproducer are this one
script). Two shapes, a against b, Fisher exact two-sided p < 0.05: runs with at least one `ftruncate()` -1 `EBUSY`;
runs where shrinks all but stop (fewer than 100 return 0; runs without `EBUSY` have about 300 or more). Also counted:
failed recovery drives per tree. PENDING.

Trace of one stuck run (after the series): `scripts/evidence/k204/trunc_hooks.py`. PENDING.
