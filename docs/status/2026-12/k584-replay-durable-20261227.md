# K584: the replay writes what it read again

- Verdict: PASS for the unit and lists below; TSan, a power-cut run and a mounted cell: NOTRUN.
- Source: claude/k584-replay-durable on f5568dc35f30 (release/1.0.2). Red 79f58622ab; final code d04489047c, tests to 53772dd338.
- efs4 (aarch64 VM, Fedora 42, XFS), `scripts/tests_for.py kv` list: 53 of 53 rc 0 and ASan 7 run, 0 failed, at
  d04489047c (code equal to the head's). The unit at 53772dd338: PASS plain and ASan.
- Reproduce: `python3 tests/test_kv_wal_faults.py` (also with `WAL_TEST_CFLAGS='-fsanitize=address,undefined'`).
- Start cost, Mac, one part of 100-byte records, three starts: 8 MiB 0.015 s (0.010 s before), 128 MiB 0.16 to 0.20 s
  (0.15 s before); with two writes per record it was 0.38 s and 5.6 to 6.1 s. Not measured on a server host.

- Join 1e1c9a734fc9, ORCD: this unit ran under TSan and ASan and passed. The join's lists and gate cells are on the
  [Raft-log page](k584-raft-log-20261227.md); the verdict line above is the metadata half's own, before the join. The join's
  `tests_for.py kv` runs had 51 commands; why the efs4 run below counted 53 was not looked into.

## Disk model in the test

Pages of 4 KiB. A failed `fdatasync` drops the dirty marks and writes nothing; a later one writes only pages written
since. A power cut puts back the last synced bytes and length. It is a model of the Linux page cache, not a run of one.

| Case (batch of B is over two pages, its sync fails, then restart without reboot, C and D synced, power cut) | f5568dc35f30 | repair |
|---|---|---|
| the part switches before the next append | opens, C and D gone | all there |
| C and D appended in the same part | open refused (EFS_ERR_PROTO) | all there |
| B's sync was the part's first (header not on disk) | opens, C and D gone | all there |
| the open cannot write, or cannot sync | (no write) | refused, both parts kept |

Removing the rewrite turns every row red. A rewrite that starts after the header stays green: the first record shares
page 0 with the header.

## At the member

The KV cursor is in the batch of each entry's rows, so it goes back with lost rows, and `applied.N` is not written
while the cursor covers the index: the raft log normally applies them again (by source, not run). They stay lost where
`applied.N` or a log cut is above the surviving cursor.

## Not changed

A part whose header reads as zero or does not continue the older one is still removed without a word, and the process
does not stop on a failed KV sync.
