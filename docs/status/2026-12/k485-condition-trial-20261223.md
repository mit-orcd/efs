# K485/K482: the condition on the whole-image refusal (Dec 23)

The commit that carries this page puts the line in src/client/write.c on K474's head 16bfe3049; host gates for it:
**NOTRUN**. The mounted figures below are from scratch builds. Verdict: the condition ends the reads that the refusal causes. It does not end the second cause (rows taken before the
commit). Lead's line, in efs_dcache_copy() and efs_dcache_overlay(): `!spans` becomes
`(!spans || (e->base_gen == EFS_CHUNK_BASE_UNCOND && dcache_unpublished(e)))`.

Script: scripts/evidence/k485/serve_cond.py MOUNT_A MOUNT_B NAME (PART=1: 4 KiB write instead of a whole one;
BUFFERED=1: no O_DIRECT). fcstor006, two mounts, 3 RDMA members, builds devel afccb6613, K473 fix 3d1367b9292e,
1.0 d6c2a095ec2a, each as is and with the line. 200 reads per loop; a loop is "bad" if any read was wrong.

| build | whole write, O_DIRECT, bad loops of 18 | whole write, buffered, of 18 | 4 KiB write, O_DIRECT, of 12 |
|---|---|---|---|
| devel | 4 | 5 | 0 |
| devel + line | 0 | 0 | 1 (1 read) |
| K473 fix | 12 (up to 200 of 200) | 14 (up to 200 of 200) | 1 (3 reads) |
| K473 fix + line | 0 | 1 (1 read) | 1 (1 read) |
| 1.0 | not run | 10 (1 to 14 of 200) | 0 |
| 1.0 + line | not run | 0 | 0 |

- Both symptoms are in the loops: old bytes (row with a delta) and zeros (row cut by ftruncate(), K482).
- A program without O_DIRECT sees it: 1.0 too.
- The truncate and second-mount cells never reach the new clause (0 reach prints in the +line build; the same print
  gives 4 in the 18 loops). Their PASS says nothing about the line. Why the state is not reached:
  own ftruncate(): ops.c resize_file() reports the file first. Second mount holding the file: write() itself does not
  return until its REPORT is answered (held with scripts/evidence/k485/k485_hold.py, the pwrite() blocked). Second mount opening after the
  write() returned (LATE=1 HELD=cut0|cuthalf|write4k): it waits for the REPORT, and a read() issued here waits too and
  then returns the write. A REPORT refused as STALE (K62 replay) is not reached.
- Second cause, line applied: scripts/evidence/k485/k485_race.py R2 still returns all 512 KiB old.
- Given-up write (scratch unit: test_k485 harness, byte lost at CS/2, dcache_cut_at_lost, row with a span): without the
  line read() returns the old bytes while the next flush stores the new ones below the cut and zeros after; with the
  line read() returns what is stored.
- Not answered: the row state at the random test's nine reads; the traces do not record it and 60 traced runs had none.
Raw logs, not in git: fcstor006 ~/orcd/scratch/efs/a7f60e658-k485cond.

## Why another mount cannot change the chunk while this mount's finished write() is unreported (by source)

Lines are devel afccb6613.
1. A write() that returns before its REPORT is a cached one: `use->shared = !cached && !f->exclusive`
   (efs_fuse/delegation.c:1100); a shared write() publishes before it returns (efs_fuse/write.c:693). Both open and
   create attach a delegation (open.c:1761, namespace.c:282). So an unreported whole image implies an exclusive grant.
2. Another mount's open() moves EXCLUSIVE to RECALL (meta/delegation.c:477) and waits. The holder's answer closes
   admission (quiesce, delegation.c:312), reports the file (efs_append_flush_report, :353) and only then surrenders
   (:401). While that open() is being answered the image is unreported and the other mount is not yet admitted.
3. truncate() without an open: the setattr carries a barrier that drains the holder (meta_apply/attr.c:561) or, without
   one, is refused unless the file is SHARED (attr.c:564).
4. A holder that cannot report keeps the grant (FLUSH_FAILED); a fenced session's read() is EFS_ERR_FENCED
   (efs_fuse/ll_run.c:392).
So the delta or cut the clause meets is the row's older state, which the whole image replaces. Unit
(tests/test_k485_unreported_base.py, serve cases: row with a delta, row cut short, given-up byte): read() equals what the
next flush sends; red without the line, green with it.

## What else the line reaches (by source, 8842d654e)

efs_dcache_copy() is also a partial write()'s base: efs_dcache_get() -> efs_rdcache_get() (read.c:1393) ->
write.c:8706. With the line that base is this mount's own unreported image, where it was the old chunk; the bytes are
then merged into the entry. efs_dcache_overlay() is called by read.c only. The comment at ops.c:1347 (no drop for a
reader's sake) concerns clean slots; the line needs an unpublished one. Every successful delegation attach sets the
handle's delegation, so a cached write() does not run without one on a regular file.

## Gates

On the Mac (/usr/bin/python3): the six sliced-source tests of the two functions PASS; tests/test_writer_fence_merge.py
runs the new unit and takes 8 s against its 30 s row; make docs-check and test_make_test_recipe.py PASS.
**NOTRUN**: make test on a host, and the sanitizer entries of the sliced units (k274_lazy_load, the K474 race unit).
The reach cells (0 reach prints) ran while another session's rate runs were on fcstor006 by mistake (about 03:38 to
03:42 host time); no hit count is compared between arms from them.

## The other mount opens after write() returned, before the REPORT (mounted, scratch build)

scripts/evidence/k485/serve_cond.py with LATE=1 and HELD=cut0, cuthalf, write4k: the second mount's open() waits, so
does this mount's read(), which returns the written bytes; the REPORT lands first and the other mount's ftruncate() or
4 KiB write is stored after it; both mounts then read the same. PASS 3 of 3 (0 reach prints). The whole image is not
stored over the other change.

## Three alternating rounds (these supersede the one-round table above)

fcstor006, members on fcstor006/010/011 (RDMA), two mounts, scripts/evidence/k485/serve_cond.py; each round runs, per
build, without then with the line (scratch builds of devel afccb6613, K473 fix 3d1367b9292e, 1.0 d6c2a095ec2a). Cells
are loops with a wrong read / loops, then wrong reads of 200 per loop: total (worst loop).

| build | O_DIRECT whole | buffered whole | 4 KiB O_DIRECT |
|---|---|---|---|
| devel | 7/54, 11 (5) | 10/54, 43 (16) | 0/36 |
| devel + line | 0/54 | 0/54 | 0/36 |
| 1.0 | 7/54, 24 (10) | 5/54, 23 (17) | 0/36 |
| 1.0 + line | 0/54 | 0/54 | 0/36 |
| K473 fix | 38/54, 7160 (200) | 36/54, 7166 (200) | 3/36, 3 (1) |
| K473 fix + line | 0/54 | 0/54 | **3/36, 4 (2)** |

The truncate and second-mount cells: 540 PASS, 0 FAIL (they do not reach the clause, as above).

**Open:** with the line the K473 fix still gives a few wrong 4 KiB reads: 4096 old bytes (not zeros), while fsync() runs,
in the loops that write 4 KiB and the whole chunk. Cause not established (the second cause is a candidate, not shown).
devel and 1.0 with the line: none in 36 loops each. Raw log: fcstor006
~/orcd/scratch/efs/a7f60e658-k485cond/rounds.log (sha256 986987fb1ccc5888...).

The same log by the size of the read (`old` cells, whole writes; loops wrong / loops, wrong reads of 3600 in total):

| build, without the line | 1 chunk | 2 chunks | 4 chunks |
|---|---|---|---|
| K473 fix, O_DIRECT | 2/18, 2 | 18/18, 3594 | 18/18, 3564 |
| K473 fix, buffered | 0/18 | 18/18, 3593 | 18/18, 3573 |
| devel, O_DIRECT | 1/18, 1 | 1/18, 1 | 5/18, 9 |
| devel, buffered | 1/18, 1 | 3/18, 5 | 6/18, 37 |
| 1.0, O_DIRECT | 0/18 | 1/18, 1 | 6/18, 23 |
| 1.0, buffered | 0/18 | 1/18, 1 | 4/18, 22 |

With these figures and the two tables above, the pages that cite the log no longer need the file.


## base_gen can be ahead of the body (K474 session's table, commit 001807be4): the line is not affected

The line reads base_gen only as the whole-image mark (== EFS_CHUNK_BASE_UNCOND). Every later write of a generation into
an existing entry keeps the mark: src/client/write.c (this branch) 9616, 10243, 12000 and 12974 each assign only when
base_gen != UNCOND; a new or replaced body sets its own (9060, 9206). By source. The generation comparison in
dcache_image_current() (the other arm of the same condition, unchanged by this commit) is what the table questions; not
examined here.
