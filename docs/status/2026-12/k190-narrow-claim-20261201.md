# K190 piece 3, piece A: the narrowed claim (Dec 1)

Row [K190](../k/K190.md) (blocks alpha), piece A of the [design](k190-piece3-design-20261201.md). **Verdict: PASS for
what was run. Not run: a gate, TSan, a live reproduction of the fixed interleaving, more than 3 members.** K190 stays
open.

Tested commit `5b4f64943` (code and unit test) on devel `73b759e8a`. The branch then merged devel `f6776ed5b` (no change
under `src` or `include`); on that head only the unit test, `make docs-check` and `test_make_test_recipe` were run again,
on the Mac.

## What changes for a program

Mount A rewrites bytes inside a file's size and also writes past it, then `fsync()`s. Mount B calls `stat()` and
`read()` meanwhile.

| | Devel | This commit |
|---|---|---|
| the record of rewritten old bytes applies before the record past the old size | `stat()` already shows the new size; `read()` of the new range returns zeros, no errno; they stay if that record is lost and A's host dies ([D70](../decisions.md)) | `stat()` shows the old size until a record past it applies |

- **Removed:** that transient, where a `REPORT` holds one record past the old size and otherwise only one-chunk
  rewrites inside it.
- **Left until piece D:** zeros under the new size between several records past the old size, and an early new size
  from a multi-chunk rewrite inside it (below).
- **A rewrite inside the old size sends the same records as today,** with the same entries and waits. Where no record of
  the file reaches past the old size every claim is unchanged; beside an extending record only the claim value of the
  one-chunk rewrites is lower.

Stored difference: such a rewrite no longer raises the end held by its lane or by the inode row. Nothing else is stored
differently, and no call returns a new errno.

## The rule (`host_pub_narrow`)

The member reads the size the file already has (inode row and the active lanes of the current content epoch, once a
file and `REPORT`). A one-chunk record whose written end is at or below it claims at most that size, if another record
of the file reaches past it and so still carries the new size. Claims stay as before for: a file with one record in the
`REPORT`, an owed `O_APPEND` end ([K194](../k/K194.md)), an open `O_APPEND` reservation, a command of another content
epoch or file generation than the size read, and every multi-record unit (its transaction id hashes its claims, so a
re-sent `REPORT` has to carry the same ones whatever the size is by then).

## Not fixed by this piece

- **Two or more records past the old size:** one applying alone still shows the new size with zeros where the others
  belong, until they apply. This is the set, piece D.
- **A multi-chunk rewrite inside the old size** published as a unit still claims the new size.
- A one-chunk record that starts inside the old size and ends past it counts as past it.
- The design's first look at the record lanes only was not built: all active lanes are read at once.
- The size is read from the serving member's own copy. Where that is low (a lagging or absent metadata group) fewer
  claims are lowered, never more. Not exercised: all runs had 3 members, each holding every group.

**Cost by reading:** for each file with two or more records in a `REPORT` (at most 4,096 of 8,192 records), the append
state, the inode row and one read per active lane (at most 64), all local. The many-file drain was not measured.

## Environment

fcstor009, kernel 5.14.0-687.39.1.el9_8, gcc 11.5.0, Python 3.9.25. Three members and the mounts on one host over TCP,
ports 19700 to 19799, test trees under `/tmp/efs-k190-n1` (deleted after), FUSE through a private libfuse, store quota
8 GiB for the stream runs, the tests' own settings otherwise. Binaries, first 16 hex of sha256:

| Tree | efsd | efs-fuse | tests/faults/efsd |
|---|---|---|---|
| devel `73b759e8a` | `11cea17de6a85d09` | `a8b15fed4c7b3d4c` | `9443079abfb051b6` |
| `5b4f64943` | `41db25fbb4d2ea06` | `accf4706b014b253` | `460c3f8b8bc7a236` |

Both builds gave the same 4 compiler warnings.

## Results

| Check | Result |
|---|---|
| `tests/test_k190_cut.py` (new cases: lowered, boundary, never raised, units kept, no record past, per file, every exemption; call site by source order) | PASS, Mac and fcstor009; ASan `k190_cut` PASS |
| [`narrow_mutants.py`](../../../scripts/evidence/k190/narrow_mutants.py), Mac | 10 of 10 killed, among them "no lowering" (devel's behaviour) and "call removed" |
| `test_meta_apply`, `test_pub_stage`, `test_k211_pin_claim` | PASS |
| 30 Python harnesses over `REPORT`, publication, transaction and append code, with IP sockets refused | 29 PASS; `test_k152_double_stale` needs sockets and passed in the live run |
| Live: `k190_size_past_refused` (12 cases), `k190_swept_base_live`, `k152_double_stale`, `k209_late_prepare`, `pub_unit_forward_abort`, `k43_coordinator_kill`, `k211_append_beside`, `k207_otrunc_writer` | 8 of 8 PASS |
| Does the rule fire live | yes: 22 claims lowered in one run of `shared inside-single inside-units` (PASS), all cases with the member's refusal fault on; 0 in 3 runs of the sequential stream below |
| `make docs-check`, `test_code_graph`, `test_make_test_recipe` (no new budgets row; 1676 s of 1750) | PASS |

There is no live case for the table at the top: no fault hook holds one record's apply back while another's runs. On
devel the unit test does not compile (the function is new); its evidence against devel is the "no lowering" mutant.

## Speed

[`stream_rate.py`](../../../scripts/evidence/k190/stream_rate.py)` 1024 16 128` (one writer, 1 GiB in 128 KiB calls,
`fsync()` per 16 MiB), 18 rounds a tree, trees alternating. Every run: size and content exact, no `report-sync-fail`.

| | devel | this commit |
|---|---|---|
| all 18 rounds, median / mean MiB/s | 175.4 / 163.9 | 159.1 / 158.4 |
| runs with an `fsync()` over 0.5 s | 8 | 11 |
| median of the other runs, MiB/s | 177.6 | 180.4 |
| rounds 1 to 6: median; slow runs | 177.2; 2 | 141.1; 5 |
| rounds 7 to 18: median; slow runs | 167.1; 6 | 167.1; 6 |

This commit over devel: **0.80** by the design's yardstick on rounds 1 to 6, 1.00 on rounds 7 to 18, 0.91 over all 18
medians, 0.97 over the means, 1.02 on the runs without a slow call. A 6-round median on this host cannot judge a 0.95
target while that call occurs.

In all 13 slow runs whose logs were kept (rounds 7 to 18 and one probe run) the slow call is the **first** `fsync()`,
807 to 1628 ms in `flush_ms`, the mount's data upload, with `report_ms=0`; the change is in the member's `REPORT`
handling and lowered no claim in this workload. No cost is shown. The first six rounds' logs were not kept, so their
imbalance is unattributed; the next twelve do not repeat it.

**Seen on devel, not this row, cause not looked for:** the first `fsync()` of a new file, 16 MiB written, takes 0.8 or
1.6 s in about half of the runs (about 0.1 s otherwise). It returns 0 with the bytes correct.

## Reproduce

Build both trees (`make -j16 efsd efs-fuse efs-mgmt libefs.a tests/faults/efsd`), then from the top of the tree, one at
a time, with `EFS_EVIDENCE_PORTS=19700-19799` and a private `TMPDIR` (needs `/dev/fuse` and libfuse 3):

```sh
python3 tests/test_k190_cut.py
EFS_SAN_ONLY=k190_cut bash tests/sanitizer_check.sh asan
python3 scripts/evidence/k190/narrow_mutants.py
python3 tests/test_k190_size_past_refused.py            # and each other live test named above
python3 scripts/evidence/k190/narrow_probe.py keep .     # scratch tree only
K190_KEEP=/tmp/slow python3 scripts/evidence/k190/stream_rate.py 1024 16 128
python3 scripts/evidence/k190/narrow_probe.py count . /tmp/narrow.probe   # scratch tree only; rebuild the members
```

The socket-refusing wrapper is [`nonet.c`](../../../scripts/evidence/k171/nonet.c). Each run was bounded at 290 s
(stream rounds 7 to 18 at 200 s); processes and mounts under the trees were swept after each, and the trees deleted at
the end.

Logs, host scripts and manifests (one archive, outside Git): `~/efs-artifacts/k190-20261130/narrow/` on the Mac and in
the ORCD home; `SHA256SUMS` sha256
`90ad0bb597fa7ec17f35df46cae470c86eb28cef1af98d2b06d094c899996e4f`.
