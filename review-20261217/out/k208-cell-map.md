# K208 cell map: old shrink test against mounted.py

Source only. No host was used and no code changed.

- Old test: `tests/test_k208_shrink_beside_fsync.py` at devel `a09f3ea1d`.
- Mounted: `scripts/evidence/k208/mounted.py` at devel `a09f3ea1d`. It has 11 cell names (noncut, raced, samelane, held, history, restart, cutting, storm1m, signal, pinned, killed). Each runs in both placements, `together` and `split`. The placement only moves the leaders, so the cell set is the same in both.
- Basis: K208 row, Dec 11 disposition, owed item 2 (`docs/status/k/K208.md`), and `docs/status/2026-12/review-sessions-20261217/vm-mounted-proofs.md` (old test 21 of 21 red on "tested nothing"; mounted together and split green on xefs1).
- Why the old cells now fail: merge `c942afae2` (0ac5c6451, Dec 11) accepts a publication that no shrink cut. A shrink that cuts none of A's bytes no longer makes A stale. The old test still requires refusals on shrinks that cut nothing.

## Old test: what every cell checks

Common to all seven cells: every `pwrite()` returns its count; every `fsync()`, `close()` and `ftruncate()` succeeds; no stale round A logs has `pull_ms` of 2000 or more; at the end B reads A's last acknowledged bytes and both mounts see the last size. The 2000 ms bound is on the writer-view wait that `c942afae2` removed. The longest `pull_ms` in the 21 runs was 78.

## Map

"Floor" is a minimum refused-round count the old cell requires. "Ceiling" is a maximum that mounted.py requires.

| Old cell | What the old cell asserts (beyond the common checks) | mounted.py cell asserting the same | Verdict |
|---|---|---|---|
| single | Five rounds, each one sequential: shrink, 128 KiB write at 0, shrink, 1 MiB write at 8 MiB. Floor of 1 stale round. | none. Closest: `held` shrink-then-extend (refused 1 or more, bytes of A). | **Delete.** The shrink and the write run one after the other, so no publication is captured before a shrink, and a sequential shape cannot go stale. The racing form is `held shrink-then-extend`. |
| large | One shrink, then one 8 MiB write at 16 MiB. Floor of 1. | none. mounted.py has no 8 MiB cell; closest `storm1m` (1 MiB). | **Move into mounted.py first, then delete.** Same sequential shape; the 8 MiB size exists only in the old test. |
| storm first | Two seconds of back-to-back shrinks beside one 1 MiB write of chunks never written before. Floor of 1. | `noncut` first use: far shrinks, one chunk, ceiling of 1. | **Keep.** Not among the five: still refused in 20 of 21 runs (the guard fired once, run 20). Move into mounted.py first: the unwritten 1 MiB case is not covered. |
| storm over | Two seconds of back-to-back shrinks beside one 1 MiB write over 1 MiB already published. Floor of 1. | `storm1m`: eight seconds of far shrinks beside 1 MiB writes over published data. Same error and byte checks; ceiling of writes/4, no floor. | **Delete.** `storm1m` runs the same published shape with the same error and byte checks. The floor only tested the pre-fix stale path. Failed in 17 of 21 runs. |
| storm mixed | Two seconds of back-to-back shrinks beside 1 MiB over one published chunk and seven unwritten. Floor of 1. | none. `storm1m` is all published; `noncut` is one chunk. | **Keep.** Not among the five: it never failed in the 21 runs. Move into mounted.py first: a mixed 1 MiB write is not covered. |
| burst | 30 shrinks 0.2 s apart; 1 MiB writes round the first 8 MiB until B is done, each block written twice. Floor of 5. | none. Closest: `cutting` (cuts into one chunk for 40 s); `samelane` (two writers, far shrinks, no floor). | **Move into mounted.py first, then delete.** A re-shape is possible: cut into the 8 MiB blocks and extend back. But a cut zeroes acknowledged bytes, so the final read would have to change, and `cutting` already covers repeated cuts on one chunk. Failed in 16 of 21 runs. |
| chunk | 30 shrinks 0.2 s apart; 128 KiB writes round four chunks. Floor of 5. | none. Closest: `cutting` (one chunk). | **Move into mounted.py first, then delete.** Same reason as burst. Failed in 21 of 21 runs. |

## Conflict to note

`noncut` (far shrinks on used lanes) requires 0 refused rounds. Old single, large, storm first and burst require 1 or more on the same kind of shrink. The two tests assert opposite counts for the same shape. The old floors are the pre-fix behaviour. That is why the verdicts above delete them rather than re-shape them.

## Not decided here

- Which of these five verdicts fable accepts. The "delete" and "move first" lines are my reading from the code, not a run.
- Whether the old guard stays. The K208 row says the guard stays for every remaining cell.
