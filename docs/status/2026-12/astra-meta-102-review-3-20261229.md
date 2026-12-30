# Astra's metadata database package 3, reviewed (fable, Dec 29, 2026)

Branch `astra/meta-102` at `2ec91b4421` (86 commits ahead of devel, 70 behind). Reports:
`review-20261217/out/astra-meta-102-status-3.md` and `astra-meta-102-fill-2.md` (not committed; not reworded yet).
Nothing was re-run by me. Next text: `review-20261217/in/astra-meta-102-next-3-20261229.md`.

## What I agree with

1. **Start check `51e84f9b62`**: a member starts when the group 2 membership record is missing and the group 0
   record was read and matches; 20 of 20 restarts (12 with group 2 missing on all three members); missing group 0,
   an unreadable record and a different record still decline. 1.0.2 declines these stores (identity 18 against 16):
   expected.
2. **The database alone, three metadata-only members and the load program on fcstor011 (alone), TCP loopback:**
   67,108,864 empty files in directories of 50,000, every batch read back; 28.65 GiB per member (458 bytes per
   file); 8,347 creates/s over the last 2^20 with 32 workers; one worker 1,520 creates/s. Leader: 2.0 fdatasync
   and 2.0 pwrite64 calls per create with one worker, 0.39 fdatasync with 32.
3. **A follower's first answer after a restart takes longer with more files**: 1.8 s at 2^20, 7.5 s at 2^22, 25.2 s
   at 2^26. A cost that grows with the data; what it is made of is not known yet.
4. **Projection to 2^32** (from A, straight line): about 6 days, 1.79 TiB per member. Not started; Mike's decision.

## Open, and the most important result

**Cluster B (directories of 200,000 files): the listing of one directory returned 200,002 entries for 200,000
created.** Astra stopped there, rightly. `src/meta/meta_apply/readdir.c` is unchanged between the 1.0.2 tag and the
branch (checked by me, empty diff), so this may be a property of 1.0.2: readdir() of a directory past the spread
threshold returning a name twice, or two entries stored beyond those answered. Which of the two, or a counting
error of the load program, is not known. Cluster B's first batch was also 5.6 times slower than A's (1,543 against
8,629 creates/s), which fits what package D found on a mount: past the threshold half of the creates are
transactions over both groups.

## Not done

The join with devel asked for in `astra-meta-102-merge-prep-20261229.md`: the branch still carries about 1,100 lines
that devel removed in `68e4a39a73` (checked: `git diff --shortstat devel astra/meta-102` over the five client
files). It is steps 1 to 4 of the next text, which replaces the earlier one.

## For the rows (the tech lead's)

- The count of 200,002 is explained: [the load program counted two names twice](listing-200002-20261229.md); the directory holds 200,000. No row.
- Start time of a follower growing with the file count: 25 s at 67 million files.
