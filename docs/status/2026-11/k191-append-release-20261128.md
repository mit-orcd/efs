# K191: a failed append's reservation is released, server part (Nov 28 2026)

Verdict: **PASS on intel2 for the server part: units, source tests and the append cluster tests. FAIL, and
also on devel at the same line: the live revoked-session case. NOTRUN: full gate, sanitizers, RDMA. The row is not
closed: two cases need the client (below).** Row [K191](../k/K191.md). Branch `claude/k191-append-release` from devel `b530741b8`; tested
source `87d4188e7`.

## What an application sees

One file opened `O_APPEND`, a `write()` of n bytes that returned -1 `EIO`. POSIX: the file is as it was.

| The reservation of that write | devel `b530741b8` | with this change |
|---|---|---|
| abandoned by the mount, and the last one | `stat()` size grows by n; `read()` there gives NUL | size and content unchanged |
| unpublished when the mount's session is revoked | NUL bytes | released, from the highest one down |
| met by the last close, owner revoked | NUL bytes | released (`BUSY` while the revoke runs) |
| met by the last close, owner live | NUL bytes | unchanged |

## The rule

A reservation is released (row deleted, watermark back to its offset, size not raised, next append granted that
offset) only where the server can tell that its owner will never publish into it: an abandoned identity or a revoked
session. It must also end at the watermark, have nothing published past its offset, and no publication staged on the
file may reach past it. Anything else is resolved as before, a range that reads NUL. A hole with `EIO` to its writer
is the lesser harm than a release that lets another client's successful append be written over. Protocol text:
[data.md](../../how-it-works/protocols/data.md).

A live owner's last close keeps the hole: the server cannot tell an undelivered abandon (release would be right) from
a `write()` that succeeded before a failed `close()`, whose bytes the mount still holds and publishes later.

No wire message and no row encoding changed; no fresh format.

## What remains

All keep the behaviour of devel.

1. Last close by a live owner after an abandon it never delivered (the client stops after 10 s): size includes n,
   `read()` gives NUL.
2. A later reservation of the same mount stands behind the failed one: NUL bytes between the earlier data and the
   later append.
3. The writer died with part of the range published: the stored bytes, NUL for the rest.
4. A publication reaching past the offset is being applied at the moment of the release: hole. One staged while the
   release is being prepared makes that abandon answer `BUSY`; the next attempt writes the hole.
5. Not changed; read from the code, not run: a reservation does not look at publications still being applied, so
   another mount's `pwrite()` at or past end of file may be written over by an append granted meanwhile. A released
   offset is open to the same race.

1 and 2 need the client to retry an abandon until it is answered and to send no later reservation and no lease CLOSE
of that file before that. No client file is changed here.

## Checks and results

Host intel2, one machine, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, 8 cores; local XFS under
`$HOME`; every cluster is three daemons (four in the live case) on loopback, TCP, buffered, default quota of the test
harness. Build of `87d4188e7`: `make -j8`, 5 warnings, the same lines as devel `b530741b8`.

| binary | sha256 |
|---|---|
| `efsd` | `2dd59829ab1dccc2ba73f6341c8a7930eff910a6dbfd1afd4f780eaeb162b6a7` |
| `efs-fuse` | `562b4c047978890e0741fe259d0c07f85356f6c75ff84b5174ae45d4ffcf982e` |
| `libefs.a` | `cb617aa556e6b01ca3f4a06d66a51bdfc996e6430100d171ac989e3eaf6469e5` |
| `tests/faults/efsd` | `c5e2ad7ed97b064aa81694e259d73b5a01191e67a0e54c0611479ef2ce7cf4c1` |
| `tests/faults/symlink-replay-client` | `727a38345a9ed24469a9c5108e6edeb537182f817951432f45c66cb14d892c52` |

| set | result |
|---|---|
| C tests: append cleanup, transaction, interleave, receipt, owned capture, publication stage, meta apply, txn (three), session fence guard, expiry, sim | 13 of 13 exit 0 |
| Python tests that name `csrc` | 238 of 238 exit 0 |
| Other source-reading tests | 30 of 30 exit 0; 3 cluster tests in that list not run (`k168_hint_down`, `k22_leader_admission`, `stage3_h_correlation`) |
| `k191_failed_append` (4 s), `k188_held_append` (`rewrite`, `cut`, all cases) | exit 0 |
| `k129_dead_appender` (31 s), `k129_idle_appender`, `k137_shared_append`, `k137_foreign_hold`, `k142_ordered_wait`, `k114_false_cut append` | exit 0 |
| `k121_late_truncate` (`fenced`, `session`), `k42_reap_owed`, `k54_member_down_fence` | exit 0 |
| `tests/live/gc_reclamation.py --session-append` | **FAIL**, see below |

The live case aborts in `tests/live/session_append.c:35` at the call on line 72: a session `FINISH` that the helper
expects to be refused `BUSY` is answered `OK`. Devel `b530741b8` prints the same six replies (command, subcommand,
result) and aborts the same way. It
stops before the file's size is read, so this branch's change to that case's expected size is **not verified**.

After that run one unit case was tightened (`staged_publication_keeps_range` admits its ticket first, so the late
`BUSY` is the stage `PREPARE`'s own); the file passes on the Mac and was not rerun on Linux. The new and changed
Python tests compile under Python 3.9.6 on the Mac; intel2 ran them on 3.12.15 only.

On the Mac the 11 other catalogued append tests (`scripts/tests_for.py` for the changed parts) exit 0. Removing the
second staged-publication check makes `staged_publication_keeps_range` fail.

A first run of `3237c2b34` (before the staged-publication fix) on the same host passed the same sets; its C list
named `test_txn_batch_apply`, which is a Python test, and reported it as a build failure.

Raw logs, outside Git: `~/efs-artifacts/k191-append-release-20261128/` on the Mac (`k191-all.tgz`
`e09302e2c1fca8a4c2539ab33e5666a0f815999598a25f624a849df3ae12510e`, `k191-logs.tgz`
`827981ae3587f116ce51696fe9ec7b6fed930ac1e771ac048e1f447272395708`). The work directory on intel2 is removed.

## Baseline

On devel `b530741b8`, same host, with this branch's two tests copied in:

- `test_k191_failed_append.py` FAIL: `stat()` on both mounts 262,144 bytes, want 131,072; the other mount read
  393,216 bytes, zeros in [131072, 262144).
- `test_k129_dead_appender.py` FAIL: size after the fence 16,384, want 8,192.

On the Mac, `tests/test_append_cleanup.c` fails on devel in `abandoned_lost_reply`, `fenced_lost_reply`,
`fenced_rows_highest_first`, `abandon_order`, `release_applied_twice` and `old_identity_new_row`;
`tests/test_k191_close_step.py` fails against devel's `raft_host.c` (`EFS_RAFT_HOST_SOURCE`). On `3237c2b34`, the
first version of this change, `staged_publication_keeps_range` fails: a release went ahead under a staged
publication.

## Reproduce

Linux with FUSE 3 and libibverbs headers, any host with about 10 GiB free. The cluster tests start their own daemons
on loopback and remove their directories.

```bash
make -j8 efsd efs-fuse efs-mgmt libefs.a tests/faults/efsd tests/faults/symlink-replay-client
```

```bash
for t in test_append_cleanup test_append_transaction test_append_interleave test_append_receipt test_pub_stage; do make tests/$t && ./tests/$t || break; done
```

```bash
for t in test_k191_close_step test_k191_failed_append test_k129_dead_appender; do python3 tests/$t.py || break; done
```

The live revoked-session case takes two scratch directories and four loopback ports from `--port`; it keeps its
directories, which are removed by hand afterwards.

```bash
python3 tests/live/gc_reclamation.py --session-append --port 18860 --root "$PWD/g1" --root "$PWD/g2"
```

## Limits and gates not run

NOTRUN: full gate, TSan, ASan, gcc 11 frames, RDMA, 6 and 9 member clusters, `tests/stress/raft_host_smoke.sh`
(its expected size after a fence changed), `gc_reclamation.py --deferred-close` (the live last close of a live owner
over 64 open reservations; the close-step test here covers only its routing), a run under Python 3.9, the live append
failover run (its accounting no longer demands a hole),
devel with protocol 8.
