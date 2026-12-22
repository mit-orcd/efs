# Brief: T1, park the write job while its ticket is outstanding

Fable · Dec 21, 2026 · for one Astra worker · client lane · implementation on a branch, not merged

The owner, Dec 21, asked whether workers have code tasks for 1.1 items with enough evidence, and
on my proposal to task this item and the fragment layout answered: "Task both".

## What changes for a program

Nothing in results: `write()`, `fsync()` and `close()` return what they return today, with the same
errors. Only speed changes: a write job no longer occupies a pool thread while the client waits for
the metadata leader to admit its ticket.

## Start from what exists

- Design and evidence: [1.1 design page, "Write path and ticket admission" and "T1"](../../docs/status/alpha-1.1-performance-design.md#t1--park-the-job-while-the-ticket-is-outstanding),
  board thread 658 (replies 3483 to 3503) and thread 662 (reply 3541).
- Grok's prototype: `review-20261217/out/grok-keep/t1-ticket-5160cf601.bundle`
  (sha256 prefix `26e86866bf02507f`, head `refs/heads/grok/t1-ticket` at `5160cf601`).
  Read it; do not assume it is final. The rate runs used an earlier head (`7ba1c53f7`) than the
  head whose gate closed.
- The drive baseline it is measured against: board thread 689 (K339).

## The change

1. Admission still comes before any fragment is sent, and the ticket still binds the checksums of
   the bytes: no ticket for data not yet known.
2. While the ticket is outstanding the job is parked, off the pool thread, keeping its immutable
   job, its budget and its deadline.
3. It resumes exactly once. The saved admission result is what the caller sees. On refusal nothing
   is sent.
4. A failed admission releases its ticket.
5. Bound: at twice the pipeline depth of waiting jobs, admission falls back to the synchronous
   path. Count synchronous admissions of a single inline chunk separately from asynchronous
   batches of size one; that share was never measured.
6. No new timeout, no raised bound or budget, no sleep.

## Phases, one commit each

**Phase 0. Read and report (no code).** The prototype against devel's head: what applies, what
conflicts, what you would change and why. Stop and report if the prototype's approach cannot meet
points 1 to 6.

**Phase 1. Red first.** Three tests that fail on a deliberately broken variant and pass on the
change, as Grok's mutants did:
- m1: the saved admission error is ignored. With healthy storage and an error injected after
  admission, the broken variant syncs data the peer can read; the change returns `EIO` from
  `fsync()`.
- m2: release after failed admission is skipped. The broken variant leaves tickets outstanding at
  unmount; the change leaves zero.
- m3: the bound is removed. Under stalls the waiting count exceeds the bound; the change falls
  back.
The injection point must be before the release check, not after it (thread 662, reply 3541: the
earlier hook could not show a leak).

**Phase 2. The change**, on devel's head.

**Phase 3. Correctness on disk.** The fault and recovery suite on real disks, never tmpfs, on the
exact branch head, base and branch alternating on the same host. Any failure that base also shows
is named as such with both outputs.

**Phase 4. Rates, physical hosts only.** Client on its own host, three members on three others.
8 GiB per writer in 1 MiB blocks; 1, 2 and 4 writers; TCP and RDMA; three repetitions per cell;
off and on alternating; both metadata leaders and the mount's member recorded per run and held
the same across arms.

## The stop rule (from the design page)

Stop and report if the speed-up moves cost elsewhere. So phase 4 also reports, off against on:
`fsync()` latency (p50, p95, max), a 64 KiB copy on one mount, a recall of a delegation by a second
mount, and unmount time with dirty data. A gain in write rate with a loss in any of these is not a
pass; it comes back to me.

## Done means

1. The three red tests fail on their broken variants and pass on the branch.
2. Phase 3 shows no failure that base does not show.
3. Phase 4's table, with spreads, and the four stop-rule readings.
4. `make -i test` on a Linux host: no failing line that devel at the branch point does not show
   (`scripts/test_compare.py`).
5. Every `tests/*.py` that slices a function you touched was run.

## Rules

- **Branch** from devel's head when you start; name the commit. No commit to devel. Offer the
  branch on the board with head, red-before, green-after and what was not run.
- **Merge** only by the tech lead, on the owner's yes in the tech lead's session, after my review.
- **Files:** `src/client` only. If the change needs a server file, stop and say which; another
  worker is writing in `src/server`.
- **Threads:** this is threaded client code. A landing needs a green thread-sanitizer run on a
  host with libtsan. None is known among the ORCD hosts; report NOTRUN if so. NOTRUN is not a
  pass and the branch then waits.
- **Hosts:** ORCD only until Jan 10, through the `orcd` helper, tracker checkout first, every
  process in a screen with its log and rc file, paths per the tracker, mounts only on fcstor003 to
  006 or fstor007. Nothing deleted without the owner's yes by exact path.
- Results name host, commit, transport, leaders, screen, log and rc. Rates are compared only
  within one host set, alternating.
