# K508: the branch where the body stays is dead code

Item: K508 (`docs/status/k/K508.md`), 1.2. **No unit written and nothing removed: for the lead to decide.** As proposed
below, K508's owed 1.2 line stays open until W1 is decided. By source at devel `69dbe9f934`; nothing
was run on a mount.

`dcache_give_up_at_stop()` keeps the body only when `efs_writer_state_owned(e->writer)` is true. In a mount it is never
true, because `e->writer` is never set. It is assigned a state in three functions (`write.c:8056`, `:8119`, `:9223`),
reached only as follows:

| Sets `e->writer` | Reached from | Caller in `src` of that |
|---|---|---|
| `efs_dcache_bind_writer_run()` | `efs_dcache_bind_writer()` | none |
| `efs_dcache_write_lane_run()` | `efs_dcache_write_lane()` | none |
| `efs_dcache_admit_lane_write_run()` | `efs_dcache_admit_lane_write()` from `efs_client_publication_admit_write()` | none |

`tests/test_publication_writeback.py` already fails when any of these names gains a use in `src` (K217).

`efs_writer_state_owned()` is therefore always false in a mount, but it is not removable alone: `write.c` asks it at
more than 20 places, and units and `tests/live/client_publication_writeback.c` use the code behind it. It belongs to the
parked publication code that the dead-code review lists as W1
(`docs/reviews/dead-code-review-20261021.md`, "keep parked or archive as one unit").

## Proposal

1. No unit for this branch.
2. Do not take out the one condition in `dcache_give_up_at_stop()` alone: freeing a body a writer state still covers
   would be wrong if the code were ever wired in, and the other places would still ask.
3. Take `efs_writer_state_owned()` and its branches out together with W1, if W1 is decided as "archive". That is an
   owner's decision and a change of its own, after the cut.
