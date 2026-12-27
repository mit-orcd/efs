# K584: the replay writes what it read again

- Verdict: unit PASS on the Mac; Linux kv list and ASan: PENDING; power-cut run and mounted cell: NOTRUN.
- Source: claude/k584-replay-durable, on f5568dc35f30 (release/1.0.2). Red 79f58622ab, repair 2736301a67.
- Reproduce: `python3 tests/test_kv_wal_faults.py` (also with `WAL_TEST_CFLAGS='-fsanitize=address,undefined'`: PASS on the Mac).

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

## Cost at a start

Each replayed part's kept bytes are written once more before the sync the open already did. Normally a few MiB (memtable
4 MiB). No byte limit found by source: a rewrite of one key grows the log and not the memtable. Time: NOTRUN.

## Not changed

A part whose header reads as zero or does not continue the older one is still removed without a word, and the process
does not stop on a failed KV sync.
