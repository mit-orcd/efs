N1 — Cross-directory rename reached 131.0/s with 24 pairs and 124.4/s with one shared pair. The 178.7 ms median gap came before the mount received the final two lookups.
N2 — Between 50,000 and 100,000 names, creates fell from 159.9 to 92.3/s and unlinks from 617.9 to 195.4/s. At 100,000, cross-group INODE_UNLINK took 6.56 ms versus 1.41 ms within the parent group.
N3 — Creates/s fell 6.31% with no files left, 11.45% in M5’s first 90 minutes and 22.11% with 1,768,419 files left. B logged ENOMEM on nine stats and three renames. A saw none.
N4 — Two leaders cut creates/s from 4,059.88 to 2,666.22. Median callback delegation rose from 9.02 to 66.45 ms. One-leader CPU sample 5 was NOTRUN during writes because the cell took 19.71 s.
N5 — All 305,640 expected files were present after restart, with no extras. All 1,000 sampled SHA-256 values matched. Status first answered at 24.06–24.07 s and reported OK at 30.01 s.
