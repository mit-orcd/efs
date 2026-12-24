# K544: the replay with no own-bytes record (2026-12-24)

Source devel `81527b8dabc8`, `src/client/write.c`, `dcache_replay_stale_ex_budgeted()`. **Table read from source; count run:
the arm was not reached in any cell (no verdict on it from a mount).** The arm: no record (`e->own` NULL), not whole
(`whole_seq` 0), `span_len` 0, `have_base`, `object_gen` set, and the row on another generation or with live spans.
It stores the fetched image and answers success.

## Who drops or never makes the record

An answer is accepted when `dcache_note_committed()` is called (2658, 4302, 12942); `committed_object` alone proves
nothing (also set at 9566, cut, and 12411, given up).

| Place (line) | Before it, what was accepted | Body left with no record and no `whole_seq`? |
|---|---|---|
| reuse, trim of idle entries (7668, 7696) | `!data` required | no body |
| typed retire / accept (8020, 8284, 8394) | cut by truncate; accepted | body freed |
| drop of a file's entries (8477, 8522) | none needed (removed) | body freed |
| `dcache_patch_full` (8635), full `apply_init` (9129) | none | no: `whole_seq` set in the same lock hold |
| partial `apply_init` (9155) | none | no: refuses with `ENOMEM` before any change if no record (9166, 9290) |
| `dcache_take` (9052) | none | no: always followed by `apply_init` |
| lane write (9240) | none | `have_base` 0: not this arm |
| body to the read cache (9420) | only from the accepted owner path (12221) | body gone |
| cut at a given-up byte (9533-9560) | given up, owed as an error | builds a record; no memory: `have_base` 0, lost noted |
| give-up at stop (9594) | given up | body freed |
| failed whole snapshot put back (10375) | refused or unanswered | no: `whole_seq` set |
| failed PUT, other put-back arms (10381-10397) | refused or unanswered | record and body kept |
| owner of the body accepted (12203) | accepted, not dirty | body freed, moved, or `have_base` 0 (K474 arm, `EIO`) |
| write calls with no memory for a record (8667, 8783, 8999) | none | `ENOMEM` before any change |

Record emptied but kept (the last arm then stores the fetched image): 12181, only after an accepted answer, keeping
the bytes written after the last fully answered point; 9557, given-up bytes.

`whole_seq` cleared: 9053 (with `dcache_take`), 9545 (cut, record built), 12179 on `object_seq >= whole_seq`. The
last one is sound because the number and the write share one counter (6851), a snapshot takes it in the lock hold that
copies the body, and an entry with an `UNCOND` base is never cut into a span (9484).

**So, by source: the arm's state comes from an accepted whole `write()` with a later upload (K500), or a given-up
byte (K508). No sequence found that leaves unanswered bytes there** (put-back, `write()` while a PUT is out, truncate,
eviction and re-read: rows above). Not run.

## The arm above (fable)

`UNCOND` is reached only with `have_base`, no record, not whole, `span_len` 0, and the compare-and-swap arm before it
refused while neither "row on another generation" nor "live spans" holds: that is, `object_gen` 0, or
`committed == object_gen` with a **masked** (truncate fence) observation. Plain "row is ours, no spans" is stored by
compare-and-swap.

## Count

Print-only commit on `claude/k544-count`: one `k544 arm= judge=` line per stale replay. The judge compares only the
last `write()`'s range to the chunk (`k544_off`, `k544_len`), kept apart from the record: `covered` (an answer at or
after it), `given-up`, `unknown` (no write noted), `same`, `DIFFER`. Limit: earlier writes' ranges are not compared.

### Run

Commit `ba6c8e324de9` (branch `claude/k544-count`), fcstor003 (shared with another private cluster), private
3 members on loopback, private libfuse 3.18.3, stores `/data1/08/k544-ba6c8e324de9/<cell>`, mounts under
`/tmp/efs/mounts/k544-ba6c8e324de9`. Build: `make libfuse LIBFUSE_VERSION=3.18.3 && make all tests/faults/efsd
tests/faults/fullwait-client`. Each cell: `K544_LOG=<file> EFS_STORE_ROOT=<dir> TMPDIR=<mounts> <command>`.

| Cell (command under `tests/` or `scripts/evidence/`) | Result | Stale replays | by arm | taken |
|---|---|---|---|---|
| `test_k501_mounted.py --tries 20` | 0 of 20 wrong | 20 | own 20 | 0 |
| `test_k501_mounted.py --alone --tries 20` | NOTRUN: setup, no background REPORT of X held | 0 | | 0 |
| `k500/cell.py` | errors 0, lost 0 | 7793 | own 7793 | 0 |
| `test_k236_cross_mount.py`: default, `--concurrent-shared-writes`, `--failed-shared-write` | pass | 0 | | not reached |
| `test_k211_append_beside.py` | pass | 0 | | not reached |
| `k208/mounted.py together` | ok | 5634 | whole 5629, absent 5 | 0 |
| `k208/mounted.py split` | ok | 4911 | whole 4908, absent 3 | 0 |

18,358 stale replays; arm taken 0, `UNCOND` arm 0, no-base 0, DIFFER 0, unknown 0. No cell reaches the arm, so the
judge was exercised only on the Mac (K500, K508 and a hand-set state). **Not run:** a mounted single writer with a
span publish followed by a STALE (no existing cell makes that STALE).
