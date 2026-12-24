# K501's cell with two mounts where the stream fills: script and pass rule (Dec 24, before any run)

## Calibration with the client delay (Dec 24): the state is out of reach by load

**NOTRUN, stopped after the 6 tries the tech lead allowed: in no try was there a background REPORT with a chunk record
to delay, so no arm was run.** devel `4d3318861a` only; client fcstor004, three members on fcstor012, RDMA. Hook
`claude/k527-hook` `98312087bb` (`EFS_FAULT_REPORT_DELAY`, at the send) plus `scripts/evidence/k527/pair_peak.py`;
script `claude/k527-pair` `54ab83b4db`, `k527_pair.py --cal SEED 6 OUT ARMS`.

| try | uploads at the check | overtaken | background REPORTs sent | stored answers per part | `read()` EIO |
|---|---|---|---|---|---|
| 1 | 373,416 | 97.3% | 6,623 | 2 | 11 |
| 2 | 313,459 | 98.1% | 6,655 | 2 | 11 |
| 3 | 283,225 | 98.0% | 6,718 | 2 | 11 |
| 4 | 252,835 | 98.5% | 6,776 | 2 | 11 |
| 5 | 244,190 | 98.8% | 6,729 | 2 | 11 |
| 6 | 93,008 | 97.7% | 6,838 | 1 | 12 |

- The delay takes the first background REPORT that carries a chunk record of the file. It took none in 90 s in any try.
- The hook works: `scripts/evidence/k527/pair_control.py` (one 1.5 GiB file, delay armed) delayed a background REPORT
  of 32 chunk records for 3 s and it then went.
- Stored answers per part are 2 in tries 1 to 5: the create's `fsync()` and the last one. So under this load the file's
  bytes were published by `fsync()` only. 97 to 99% of uploads are overtaken; why the other 1 to 3%, which are marked
  dirty, ride in no REPORT is not established.
- **Try 6 failed on devel:** `flush` EIO after 58 s, then `fsync()` EIO and `close()` EIO after 30 s each
  (`resource busy`, `efs_rc=-13`), the stream full (4,158 tickets outstanding at unmount) and `UNMOUNT DATA LOSS`:
  8 chunks never stored. The delay never engaged in that try.
- Plain build, with and without the hook, `EFS_BUILD_TIME` pinned: 143 objects, only `settings.o` differs (the hook
  count, 154 to 155); `write.o` is byte-equal.
- Not explained: the earlier counted runs held a REPORT at the member 4 to 23 s after arming.
- The rule the arms would have used (none ran): 12 rounds, one try per arm; in the state = X written, B's `fsync()` back
  before the delay ended, the stream over half between X and that; wrong = the third mount reads anything but Z; the
  bound's actions counted in that window, none in the bound arms = NOTRUN; fewer than 5 tries in the state = NOTRUN for
  that arm.
- Members stopped, hosts released. Kept: `~/orcd/scratch/efs/k527-pair/` (`hook2/`, `k527-bca85b/`, `k527-bca85c/`),
  fcstor012 `/data1/{08..13}/k527-bca85b/` and `k527-bca85c/`.

## Result (Dec 24): NOTRUN, no try reached the state

**The bound's question ("does it add wrong reads?") is not answered: the bound acted in no try in the state, because
there was none.** fcstor004 (client), fcstor012 (members, RDMA), script at `3f0abb2c8c` with the later changes through
`87b329a637`.

- Counted run: 10 tries (devel 4, bound 3, step1 3), stopped there on the tech lead's order after 6 identical misses.
  All 10: "stream not over half after the hold". 0 wrong reads and 0 stuck in 10, none of them in the state.
- Why: under the rewriter a part's stream is over half for 0.1 s or less (highest count seen in the tries looked at:
  2,049 to 2,120), and the held REPORT arrives 4 to 23 s after it was armed.
- Void tries, in no count: 11 (run 1: 5, the gate was seen late over NFS; run 2: 1, no REPORT under the rewriter; run
  3: 5, the rule changed).
- **The turned-round order (hold first, then let the stream fill) does not work on this client** (devel only, 9 tries,
  uncounted):
  - REPORT sent by A's `fsync()` in a thread, 3 tries: held within 1 s, the stream grew for under 1 s (highest 1,371
    of 4,096) and never passed half. In the one log read, the writer was blocked by the `fsync()` for the whole hold
    (`append-held ... holder_op=flush held_ms=15873`).
  - A background REPORT, 6 tries (3 with a 20 s wait, 3 with 90 s): none was sent. One of them passed half without
    any hold (highest 2,884).
- **What this says about reaching the window:** hold-first cannot fill on this client, because an `fsync()`-sent
  REPORT blocks the writer and no background REPORT is sent under the rewriter. A cell that reaches the state needs
  either a test hook that holds one REPORT at the member without blocking the writer's stream, or a unit-level
  two-mount harness. Neither is designed or built.
- **A writer pause does not send the REPORT either** (Dec 24, devel only, uncounted, tech lead asked for a trigger). The
  member hold was armed, then the writer paused for 10 or 15 s, or the writer and the reader for 15 s (6 tries). The
  member's `report held` line came 3 to 7 ms after the script's own `fsync()` each time, so it was that REPORT; no
  background REPORT of the file was seen. Six first tries are void: the gate was written where the members did not look.
- **The client hook is not used.** `claude/k527-hook` sleeps before the chunk records are filled, so what it delays would
  carry newer uploads: it is at the wrong point. The member hold already keeps a sent REPORT.
- **`read()` returns EIO on devel under this load** (the writing mount, `efs_rc=-1`, after 8,000 ms): in the `a` mount's
  log of run 1 6/6 tries, run 2 3/3, run 3 5/6, run 4 4/12, and 5 of the 6 tries of the "writer pauses 1 s" check. It was
  not counted in the counted run. The same reply under the same load is on
  `k527-crowded-stream-two-mounts-20261223.md`, which names K473.
- **Which number decides "over half":** the client's own test, `live > EFS_PUT_TICKET_MAX / 2` (more than 2,048 of
  4,096), printed as `k531-over` lines. `peak` in a try's line is coarser: it is printed only when the count passes the
  last printed one by 64, so it can be up to 63 below the real highest (calibration "peak 2,020" did pass half).
- K527 step 1 moved to `932b88ee9768` during the run; `src` differs from the built `733bce2c66` only in
  `src/client/efs_fuse/open.c` (devel's K520), `write.c` is the same.

Scripts: `scripts/evidence/k527/k527_pair.py` (the cell), `scripts/evidence/k527/pair_build.sh` (the three arms),
`scripts/evidence/k527/pair_peak.py` (the prints), `scripts/evidence/k527/pair_members.sh` (the members); devel's print
diff is `scripts/evidence/k527/devel-print.diff`.

The stores and logs stay until the tech lead has read this page.
Kept on the ORCD scratch: `~/orcd/scratch/efs/k527-pair/` (builds, `k527-bca85/` with every run's logs). Kept on
fcstor012: `/data1/{08..13}/k527-bca85/`. Members stopped, hosts released.

Hosts: client fcstor004 (mounts a, b and the reader c), members fcstor012 (three, two stores each), RDMA.
Arms, one client build each, the members always devel's EFS_FAULTS build:
devel `4d3318861a`; bound `61883062b8` (that devel with claude/k531-bounded merged); step1 `bc63de1f16` (the bound with
claude/k527-step1 `733bce2c66` merged; one test file conflicted, src merged without a conflict). Each build carries
`scripts/evidence/k527/peak.py` (samples the largest ticket stream every 100 ms).

First the calibration (`--cal`): devel, the fill only. If no part's stream passes half in 90 s, stop: NOTRUN.
Then 12 rounds, one try per round and arm, new mounts each time, the arm order rotating (36 tries, about an hour).
On mount a a writer rewrites the whole 1 MiB without a pause and a reader reads it (the load that filled: devel 3,200 to
4,100 in the kept k531-mib3 logs, the bound at most 2,050). The first part whose stream is over half full (2,048 of
4,096) is the try's part; the next REPORT of the file is held at the member, the writer stops writing [4096, 8192) of
that part, A writes X there once; B writes Z over X and fsync()s; the hold is released 2 s later. X and Z below mean
that range.

- **Over half:** a `k531-over` line for the try's stream. It comes from a 100 ms sample (devel) and also from the
  bound's own test when it answers yes (bound, step1). **The arms are not seen the same way:** the bound holds the
  stream near 2,048, which the sample alone would mostly miss. fable rules on this before the run.
- **In the state:** X was written, the member logged the hold, and a new over-half line appeared within 2 s after that.
- **Wrong read:** c reads anything but Z at [4096, 8192), after B's fsync() or after A's fsync() and close().
- **Stuck:** A's fsync() or close() or B's call fails, B does not return in 120 s, a client does not exit cleanly, or
  `UNMOUNT DATA LOSS`.

Pass rule:
1. An arm with no try in the state is NOTRUN. Fewer than 5 is reported as too few to decide, not as a pass.
2. **bound+step1 passes** with no wrong read in its tries in the state and no more stuck rounds than devel.
3. **bound** is reported beside it on the same two counts; a wrong read there and none in bound+step1 shows step 1 doing
   its work.
4. A wrong read on devel is K527 (or K501) without the bound; it is counted, and does not by itself fail the others.
5. No wrong read in any arm says "not seen in N tries in the state", not that the window is closed.

## Calibration 1 (Dec 24, fcstor004/012): stopped, writer changed

With the writer at [8192, 1 MiB) only, part 0's stream held 1 ticket while parts 1 to 7 passed half (peak 2,081): part
0's dirty bytes were one run, which goes as a span and takes no ticket. The writer now also rewrites [0, 4096), so part
0 has two runs and goes as a full image. X's range is still written by nothing but X and B. No verdict rule changed.

## Calibration 2 (Dec 24): the part is chosen by the run

A writer that leaves [4096, 8192) of a part clean never makes it a full part, so that part takes no ticket (part 0: 1
ticket in calibrations 1 and 2, the other parts up to 3,507). The writer now rewrites everything until the stream is
over half, and X goes into that part. No verdict rule changed.

## Run 1 (Dec 24): void, stopped after 5 tries

No hold engaged in time: the gate file made on the client host was seen on the member host 27 s later (measured; 0.23 s
when the member reads the directory), so the held line came after the script's 60 s wait. The member script now reads
the directory every 0.2 s. Seen in those tries and not judged: the devel try lost data at unmount (`A close` EIO,
`UNMOUNT DATA LOSS`); in each bound and step1 try B's call failed with EIO, with the late hold on the file.

## Run 2 (Dec 24): void, stopped in its first tries

With the gate seen in time, no background REPORT of the file went out within 60 s of X under the rewriter, so the hold
had nothing to catch. A now calls fsync() in a thread right after writing X: that REPORT is the one held. Its errno is
counted as stuck. No verdict rule changed.

## Run 3 (Dec 24): void, stopped after 5 tries when the rule below changed

None of the 5 was in the state (stream not over half after the hold, or no REPORT held within 60 s).

## Same means in every arm, and what the bound did in the window (fable and the tech lead, before round 1 counts)

This replaces the "Over half" bullet and fable's addition 1 where they differ.
- **Over half** is seen the same way in all three arms: a **10 ms** sample of the ledger, and the bound's own comparison
  at the bound's two code points (devel: the print alone). `by=sample` or `by=point` labels what saw it.
- Prints only: `scripts/evidence/k527/devel-print.diff` is the devel arm's whole `src` diff against plain devel: 81
  lines added, none removed (it starts one sampling thread and takes the ledger's lock briefly, so timing is not plain
  devel's). In the bound arms the one changed line is the bound's `return`, which now counts first.
- Per try in the state, on X's part, between A's write of X and B's `fsync()` returning: **bound acted** (`rec`: an
  image recorded because the stream was crowded; `full`: a span turned into a full image; bound and step1 only) and
  the **stored answers** that arrived (every arm).
- **If the bound acted in no try in the state in the bound arms, the result is NOTRUN for "does the bound add wrong
  reads"**, whatever c read, and says so in its first line; it is then still a K501 two-mount result for devel.
- Wrong reads are given per try in the state and over all tries. If the bound arms are in the state more often than
  devel, they are compared per try in the state, with both counts.
- If the calibration does not fill on this pair, it is repeated on node9900 with fcstor011 before any NOTRUN.
- local_1951adf1's clean build of the bound (`323ddf654d` against `31a003b4a5`) has the same patch-id as the bound arm
  (`cddeb7c709d75975`).

## fable's additions (accepted Dec 24, before the run)

1. Each try in the state is labelled with what saw it (`sample`, `bound-test`); every arm also gives the count by the
   sample alone, which is what compares devel like with like.
2. A wrong read counts in every try; "in the state" limits only the claim "not seen in N".
3. `git diff -- src include | git patch-id --stable`: bound arm against devel and claude/k531-bounded's own patch both
   `cddeb7c709d75975`; step1 arm against the bound arm and claude/k527-step1's (`733bce2c66`) both `b9929236210c3de3`.
   local_1951adf1 has no other clean branch of the bound that I found.
4. Stuck tries are given per arm with their lines (close() errno, `reply-eio call=ll_flush`, `UNMOUNT DATA LOSS`); a
   stuck try on devel is counted as K531's, not as a wrong read.

Use of the result: bound+step1 with tries in the state, no wrong read and no more stuck than devel supports outcome (a)
for Mike; a wrong read in the bound arm and none in step1 shows step 1 working; no wrong read anywhere is "not seen in
N". All arms carry the print, so this is not the bound's proof on plain builds (that stays with local_1951adf1). Stores
and logs of failing tries are kept until read.

Limits: the refusal of A's later upload is not forced; B's write is what makes it stale. The held REPORT stands for
"a REPORT out". The gate files are on the shared (NFS) directory, so the member may see them late; times are printed.
All three arms carry the print patch, so this is not the "bound without prints" the K531 row owes. `write()` errnos of
the storm are listed per try and are not counted as stuck; an errno on X is.

Builds: the two bound arms are my merges, not yet confirmed as the bound's build (local_1951adf1 has not answered).
Still needed before the run: member slots, address and port on fcstor012, and both hosts free.
