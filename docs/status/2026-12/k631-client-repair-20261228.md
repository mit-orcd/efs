# K631 client repair: zeros assumed from "no row" take no remembered base (2026-12-28)

Purpose: K631, the client half (decision D241, into 1.0.2; the server half is for 1.0.3). Branch
`claude/102d-k631` from `claude/102-decided` at `baf6b2dd31`; unit `5b389d8814de` + `71bd8347e582`, repair
`4a85dbd3863b`. Verdict: see the table; open items at the end.

## The defect

A flush or REPORT replay whose read of the chunk got "no row" builds the image on zeros. `cbase_apply()` then put
the base this mount remembered (K88) on that record, the server accepted it, and the zeros replaced confirmed bytes.
`fsync()` returned 0.

## The repair

The remembered base is used only for an image whose own bytes run from 0 without a hole and reach at least as far
as the image whose commit was remembered. Everything else in such an image is replaced by the program's own bytes;
any other image keeps base 0 and is judged against the committed row.

- The observation that travels with a flush's or replay's image carries that run (`efs_chunk_entry.own_run`,
  client-local; 0 means unknown and counts as assumed). Over a row only a whole cover counts.
- The K88 slot keeps the noted image's reach beside the generation (still 32 bytes); an image of unknown reach counts
  as a whole chunk. A second table of 4096 x 16 bytes (64 KiB) carries the reach from the send to the commit.
- A generation is one PUT's (`efs_meta_candidate_gen`: client uuid, session epoch, sequence, chunk), so it never
  comes back with other bytes and the hint needs no truncate epoch. A truncate() is judged by the record's content
  epoch and a rewrite by the base compare, both on the server, unchanged.
- No new message, error number, setting, wire field or server change. The drop of the hint in the pull stays.

`cbase_note()` has two callers, both this mount's own commits: the STALE round that finds its own record applied
(not by ticket), and the REPORT answered OK. A span record (`delta_len` > 0) never takes the hint; sent with base 0
it adds its own range over the committed object, which stays.

The first repair on this branch (a mark on zeros assumed from "no row") is replaced: it refused K88's short second
image and let a short image with an unknown origin through.

## What a program sees

- `fsync()`: the record with base 0 against an existing row is answered STALE and replayed. When the member catches
  up, the replay stores the right bytes. If it stays behind, the REPORT run ends at its budget (8 s without a
  progress scope) or as report-stuck, with `EIO` by the source (`EFS_ERR_STALE` has no case in the errno map). This
  end was not measured on a mount: there is no hook that holds a member behind on this branch.
- `read()`: a program **can** still see zeros. A pull that answers "no row" drops the row (`map_drop_absent`,
  `src/client/ops.c:706`) and `read()` treats a missing row as a hole (`src/client/read.c:1975`); the answer is
  reused for up to 200 ms (`map_fresh_ttl`, `ops.c:779`). Nothing is stored. The cause is the server half.

## Results (fcstor005, `1a153a2405`; before = the product of `baf6b2dd31`)

| check | result |
|---|---|
| unit, repaired (fcstor004, `1cdd8fef97`) | PASS: all arms; the K88 arms (whole and short) and the span arm accepted |
| unit, `write.c` without the repair | RED: c, d, e, f, g, behind, and the three short-image arms |
| mounted, 8 chunks of 16 pwrite()+fsync(), and a new 64 MiB file, 3 rounds each | before and after: 0 STALE rounds, 0 replays, 0 report-stuck |
| K88 live test | before and after: PASS, 0 STALE rounds |
| K122 same-chunk, alone | before 0.95 s, after 0.93 s longest call (bound 1.00 s): PASS |
| tests that cut `write.c` / `ops.c` (Linux) | 111 PASS; K527 red on the base too; 4 are not runnable this way (two need arguments, one a fault build, one the code graph) |
| `tests_for.py client/write` | 196 PASS; K122 same-chunk 2.84 s with 3 cells at once; two NOTRUN (rc 77) |
| `tests_for.py client` | `test_symlink_read_rpc.py` PASS |

Reproduce on a Linux host in a fresh tree: `make libefs.a && python3 tests/test_k631_replay_zeros.py` (red: put
`src/client/write.c` of `71bd8347e582` in place); mounted counts: `make all`, then `scripts/evidence/k631/cost.py`
with `EFS_STORE_ROOT` and `TMPDIR` set. The unit cuts the product functions out of `write.c` and runs them against
the product's publication apply; it does not run `span_of()`, the two flush paths' own lines, the REPORT loop or a
mount. The mounted writers never met a "no row" answer, so they show the cost, not the repair. No RDMA run.
