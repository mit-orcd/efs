I1 — Pauses used 2.04% of combined mount time. Median CREATE took 91.320 ms with a pause and 7.374 ms without.
I2 — Four mounts rose from 1,306 creates/s at 12 writers to about 3,000 at 48–192. One mount with 48 writers reached 1,114. Only three thread names existed.
I3 — Member 1 wrote 18.16 MB for a create in d1 before and after adding 40,000 names elsewhere, versus 94.59 MB in d2.
Evidence — All output retained. Both clusters stopped and both holds released. See paths.md.
