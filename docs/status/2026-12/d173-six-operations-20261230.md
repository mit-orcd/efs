# D173 · Six metadata operations on a retained store

Follow-up to the [wider window and scan checks](d173-window-discovery-digest-20261230.md).
One direct client uses 32 threads. No mount or fragment storage. The three
roles use the same database in place. Do not reuse any test prefix.

## Repeat

Use `scripts/evidence/d173-batch/six.mk` with the root Makefile in a clean
Linux test archive. The separate harness `scripts/evidence/d173-batch/six.c`
uses the production RPCs and benchmark bootstrap. No daemon change.
The fixture needs `/fill-1000-1000` through `/fill-1000-10999`, each
containing 1,000 empty files named `f%012u` from 1,000,000 to 10,999,999.
Reserve all three members and verify the retained store before starting.
Use the same member placement and TCP settings as the prior run.

```sh
make -j4 -f Makefile -f scripts/evidence/d173-batch/six.mk EXTRA_DEFS=-march=x86-64-v3 six
EFS_TRANSPORT=tcp ./six "$seed" "$fresh_prefix" baseline "$new_phases"
```

First resolve the 10,000 parent inodes. Round 0 warms up. Each of five
rounds looks up 65,536 names and reads their attributes by inode in a
different order. Read 128 full directories to the end cursor and check
every name. Create 32 fresh parents and 2,048 empty files. Time one rename
per file within its own parent. Verify every old name is absent and every
new name has the expected inode. Unlink only these new names, check absence,
then time 2,048 mkdir calls and check their inodes. Leave all directories.
Phase times exclude setup and explicit verification passes.

For the separate profile, use `profile` in place of `baseline` and set
`EFS_RPC_PROF=1` on the client. Filter the phases file to round 1.
`scripts/evidence/d173-batch/six_perf.py` reduces one process recording
from `perf script --ns -F time,ip,sym,dso`. Use `--clockid mono` on record
and supply the recording host's realtime minus monotonic offset in ns.
Trim 20 ms from both ends of each interval. Shares mean sampled user CPU.

Use `scripts/evidence/d173-batch/six_summary.py FOLDER` on each set of
receipts. Add `--split` or `--profile` to match the run. For separate
client timings build in another clean archive with `WAITS=1`. This
links `scripts/evidence/d173-batch/six_wait.h` only into the observation
client. The `waits` lines report calls and mean microseconds per benchmark
operation. Timings for nested calls overlap.
