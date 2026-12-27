# K580: a metadata change applied twice after a refused allocation (Dec 26)

Verdict: repaired in 1.0.1 by `d61d786205` (one line of `src/kv/kv_lsm.c`); red without it, green with it, on a mount and in units.
The row is not on this commit; further hardening of the same place is 1.0.2 work.

**Cause.** `lsm_batch_committed()` returned the error of the flush that follows a batch, after the batch and the apply cursor were logged
and readable. When the flush's allocation was refused, Raft took the entry as not applied and applied it again on that member only.
Entries that do a bounded piece of work then did two pieces there. The repair: the flush's result is not the batch's result; the next
batch asks for the flush again. 1.0 (`d6c2a095ec2a`) has the same lines.

## On a mount (fstor007, shared host, three members, functional only)

A debugger made the flush after the first truncate-sweep entry return "no memory" on the leader (member 2). 132 ranges were read, 100
of them cut with `ftruncate()` and extended again.

| Run | Result |
|---|---|
| without the repair (`b33ed49e17`), member 2 leads | all right, also after a restart of all members |
| the same, member 1 or 3 leads | 36 ranges `read()` `EIO`, all of them cut and extended; the rest right; the same after a restart |
| then `write()` and `fsync()` over the 36 | all right through every leader |
| then `ftruncate(0)`, `fsync()`, rewrite instead | 3 of 3: with member 2 leading `open()` returns `EIO`; with members 1 and 3 the file reads right |
| no refusal, same build | all right |
| with the repair (`d61d786205`), same refusal and restart | all right |

The 36 ranges here and the 37 rows in the units below are different counts, not one figure read twice.

No wrong bytes were seen. No run met the refusal without forcing it.

## Units (fcstor012)

`tests/test_k580_flush_error` wraps `calloc()` and refuses the flush's allocation once.

| Arm | Without the repair | With it |
|---|---|---|
| `sweep`: rows left after one entry (37 is right) | 0 | 37 |
| `drain`: tickets left after one entry (36 is right) | 0 | 36 |

Two more arms, written for 1.0.2 and not in this tree, were red without the repair and green with it: a conditional write taken on one
member and refused on the other, and a removed name still found on one. There the step between the two metadata groups is modelled.
At `f5568dc35f30` the arms pass plain and under both sanitizers, and the static pass is 152 of 152.

## What stays in 1.0.1

A server whose compactor thread could not start (log: `kv-compact: thread start failed`) runs on and merges inside its batches. With the
repair a failed merge there no longer reaches Raft; by reading, every later batch tries it again, and no failed or wrong call is known
from it. Refusing to start such a server is planned for 1.0.2.

Raw output: fstor007 `/data1/efs/runs/k580-2134454c/`, fcstor012 `/data1/12/k580-2134454c/out/`. Drivers: `scripts/evidence/k580/` on
branch `claude/k580-102-nomem`.
