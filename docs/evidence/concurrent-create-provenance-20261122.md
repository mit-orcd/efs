# Concurrent-create observer provenance repair, 2026-11-22

Purpose: repair the harness failure reported by the [wave 113 gate](../status/2026-11/ledger/20261122-001-wave-113.md), without claiming an EFS/product fix or changing a release verdict. Native regression **PASS**; live soak, mounted EFS and remote gates **NOTRUN**.

## Source review

Baseline `165218a331432cc0e1ef45f961e72f446e245b4d` fails
`python3 tests/test_concurrent_create_observer.py` at `prepare()` with
`ValueError: unreviewed suite`. Tested repair source:
`76ea13ceaa98478f37c9f27c3b073238d739c253` (Python scripts only, no binaries built).

The previous SHA-256 `1dad29933d47cbf06678f640a1075fb5c6f1ba557c722b2001dab522c604a9cd`
is exactly the suite at observer introduction
`1273a4d2667ce8245699ab0c7b817f539f29d847`. Review the full delta with:

```sh
git diff 1273a4d2667ce8245699ab0c7b817f539f29d847 165218a331432cc0e1ef45f961e72f446e245b4d -- tests/posix/posix_suite.py
git log --oneline 1273a4d26..165218a33 -- tests/posix/posix_suite.py
```

All changes are from `9c5314893` (filename-directory phases), `b0e7298a1`
(mtime phases), and `165218a33` (directory-listing phases). Only six top-level
definitions changed: those three cases, `invoke`, `_worker_main`, and `main`.
The latter three extend phase-marker conditions to those cases; none includes
`concurrent_creates_same_dir`. No other module-level code changed.

Reviewed invariants:

- Eight threads each write twenty distinct `tI-J` files, each containing `b'x'`;
  `wr` still uses buffered `open(..., 'wb')`, write, context exit. All threads
  join, worker exceptions fail the case, and listdir checks the count of 160.
- Workers still run in their own process sessions and publish their status.
  The CLI default and this regression use 15 seconds; the case has no larger
  budget decorator. `_run_pool` retains its monotonic deadline and group cleanup.
- `_finish_worker`, `_kill_group`, `_stop_registered`, and `_parse_cli` are unchanged,
  as are the complete workload and `wr` (also checked by location-free AST equality).
  Surviving groups still stop the run and retain the tree; ordinary completion
  removes only its owned base. No cleanup code was changed by this repair.
- The observer is unchanged apart from the reviewed hash/comment: at most nine
  cumulative rows, 1,200 admitted datagrams, no paths/payloads, nonblocking sends,
  original operation exceptions, bounded collector and signal socket cleanup.
  Wave 113's TMPDIR-aware TemporaryDirectory and Python 3.9-compatible code remain.

The reviewed suite hash is now
`08e7c4476648cf0a7cb4090147165042e3b373687b383e76e77547624f063424`.
Whole-file validation remains fail-closed. A structural allowlist was considered
but would expand the trusted acceptance surface and require proving all globals,
imports, decorators and runner dependencies. This repair intentionally requires
another review for any future suite edit, including unrelated cases.

## Native reproduction and results

Environment: Darwin arm64; Python 3.15.2 (`python3`) and Apple Python 3.9.6
(`/usr/bin/python3`); private clone, native temporary filesystem, buffered I/O,
160 one-byte files, no configured quota, no cluster/topology/transport/EFS features.
Run from the repository root, with permission to bind a temporary AF_UNIX datagram
socket and signal/reap the test's own child process groups:

```sh
python3 tests/test_concurrent_create_observer.py
/usr/bin/python3 tests/test_concurrent_create_observer.py
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
python3 tests/test_graph_community_labels.py
```

Both Python runs exit 0. The test checks all three manifest hashes, exact restoration
of the suite after removing only the observer bootstrap, refusal to overwrite a
prepared destination, and eight unreviewed-edit controls: thread count, file count,
payload, buffering, worker process group, watchdog threshold, cleanup, and an
unrelated case. Each rejects before destination creation. It executes the real
case (1,124 captured events), validates files/content, operation errors, in-flight
state, missing/full sinks, schema under `-O`, bounded retention, and collector
signal cleanup. The native runner passes; a 30-second hold with a child ignoring
SIGTERM produces the required FAIL at the unchanged 15-second gate, with total
shutdown elapsed 16.244 seconds (3.15.2) / 16.168 seconds (3.9.6). Owned native
trees are removed. TemporaryDirectory and collector finally blocks handle normal
cleanup; no raw artifacts are committed or needed to reproduce.

The first sandboxed attempt passed provenance controls but could not bind its
socket (EPERM); the successful runs used the authorized native execution context.
This is not an EFS result. Active run5a, shared checkout, mounts/services/VMs,
ledgers, and remote hosts were untouched. Integration and full remote gates remain
with the coordinator. Future suite changes still intentionally invalidate the pin.

Canonical graph: rebuilt with graphify 0.9.97 at the tested repair commit;
22,641 nodes, 94,175 edges, all eight known-bug navigation checks PASS,
zero LLM tokens. Coverage gaps remain: partial parsing of `include/efs/protocol.h`
at line 386, 86 files without extracted symbols, and 2,721 omitted unresolved
calls. These are navigation limitations, not runtime evidence.
Community-label tests: four tests PASS.
Canonical graph regression: 13 tests PASS (79.580 seconds); recorded route wording
finds the owner first. Paraphrase owner recall is only 4/24 within ten nodes
(reported, not asserted). Manifest hashes match both changed source files.

## Re-pin, 2026-11-29 (K158)

One hunk since the previous pin `5d9fa56e87a5184ec1d151926d0abaa3c675c1dff6e9b423c864f6438cb29e1b`:
`link_of_symlink` now reports inode, mode and link count of the three names inside its existing
failure branch. The observed case, its workers, `wr`, the worker bootstrap guard, the 15 s watchdog
and cleanup are untouched (`git diff fea6134da -- tests/posix/posix_suite.py`). New SHA-256:
`2cb8a90addc2af781182441815332803e7cefa356c226df950d26b6400de8913`.
