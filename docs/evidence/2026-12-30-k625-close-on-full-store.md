# K625: last close() on a full store drops what did not fit (Dec 30, 2026)

Item: [K625](../status/k/K625.md), D256. Branch `claude/104-k625` against base `4cfe00f5aa`. Host fcstor004, TCP, three members
on one host (member 3 quota 4 MiB), ports 24550-24559, buffered I/O. Stores under `/data1/05`, kept.

## Reproduce

On a mount host, with a built tree (`make all efsd efs-mgmt tests/faults/efsd tests/faults/fullwait-client`):

- cell: `EFS_STORE_ROOT=<run dir> TMPDIR=<run dir> python3 tests/test_k625_refused_append.py`
- timings: `python3 scripts/evidence/k625/close_open_time.py <built tree>` with the same variables, once per tree.

## close() and open() on the full store

Plain `efs-fuse`, five files a round, two rounds, `v1.0.3-alpha` (`cb0b11071875`) against the repair (`dc0317f30184`). The host
was held for cluster use and no other hold of it was listed; the runs are short series, not a rate result.

| median (max), ms | 1.0.3 round 1 | 1.0.3 round 2 | repair round 1 | repair round 2 |
|---|---|---|---|---|
| refused `close()`, files 1-4 and 0 | 3 (30031) | 2 (30031) | 3 (30050) | 2 (30052) |
| `open()` of the same file right after | 30 (36) | 32 (57) | 38 (42) | 34 (38) |
| worst `open()` of another file, same open-edge stripe | 7 (15) | 14 (28) | 21 (23) | 17 (24) |
| worst `open()` of another file, other stripe | 8 (17) | 10 (27) | 3 (3) | 3 (5) |

The first refused `close()` of a mount waits the whole 30 s budget on both trees; the later ones return at once. On the
repair the drop holds the file's stripe: another file on that stripe waited up to 24 ms in this series (1.0.3: up to 28 ms on
either stripe). No `close()` of a reopened descriptor failed on 1.0.3 (10 of 10) or on the repair at `dc0317f30184` (10 of 10).

Found by this measurement and repaired: at `7ea7abed7448` a read-only descriptor opened just after the refused `close()` got
`EIO` from its own `close()` in 2 of 10 (the drop recorded a loss that descriptor picked up).

## Verdicts at the branch head

| What | Head | Result |
|---|---|---|
| mounted cell (all arms) | `3d36c02d13` | PASS |
| `make -i -j8 test`, against base `4cfe00f5aa` | `f5ff8faa41`; the three units it failed beyond base re-run at `3d36c02d13` | PASS against base: `test_cli_docs` and `test_k590_resend_unhosted` fail on both |
| ASan and TSan, 25 entries that compile the changed files | `3949af5de3`; the one failed entry (a harness stub) and `open_interface` re-run at `f5ff8faa41` | PASS |
| K106 (accept, commit cut, halt, in-flight x3, poke wait, backlog `open`/`held`, flock guards 1-2), K109, `test_k191_close_step`, K285 `--quota-observation` | `3949af5de3` or `f5ff8faa41` | PASS |
| K106 backlog `full`, flock guards arm 3 | `3d36c02d13` and base | FAIL on both (`ms<10000`; an unmount left busy): not this change |

The held-CLOSE arm: while the members answer the give-back `EBUSY`, another mount's `O_APPEND` `write()` to the file returned
`EIO` after 30.06 s ("another session holds OPEN appends") and the size stayed. One held for less than that lands at the old
end once the CLOSE is answered.

**Not run:** the give-back forwarded to another member; `give-back-kept` on a mount; a mount ending before the pass completes;
a remainder of many chunks (ticket rejection is one ticket at a time under the file's stripe: about three calls a chunk, so
about 24,000 calls for 1 GiB of 128 KiB chunks). The size-record-only REPORT arriving late is argued from the source, not run.
