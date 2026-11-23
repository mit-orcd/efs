# Client cgroup memory budget — isolated qualification, 2026-11-22

**Scoped OOM regression: PASS. Full suite: FAILED/INCOMPLETE on an inherited
harness defect. Original four distributed-soak timeout causes: OPEN.**
No active VM soak, shared cluster, devel merge or deployment was changed.

## Revision and review boundary

- Deployed baseline: `5a0ecccca0db5ce0e1a6ccd5b2423d554833cb15`.
- First fix `b2a6111ee67ea4a9001a7c0ce3738e778a51a2b5`, evidence `062ee1197`:
  bound the combined body pool by half the visible cgroup-v2 ceiling; prevent
  unsigned subtraction when a 32MiB slab exceeds a small derived allowance.
- `fc563e886`: resolve membership through mountinfo roots and visible ancestors.
- `1128a0a55` and final product source
  **`a4a43451bd25574b8ce71f61ff9ce3bc83d17184`**: distinguish discovery failure
  from valid v1 membership and reserve one allocation quantum per role before
  proportional sharing, including skewed overrides.

Independent review chat `01a203ee-676e-7663-98ad-7f709f565a8c` pins a4a43451b
and resolves its two original findings with native controls. Its files are at
`/Users/mike/Documents/Codex/2026-11-22/efs-cgroup-memory-review-20261122/outputs/`.
It did not perform remote qualification; the Linux results below are this
investigation's evidence. No product changes followed the final freeze.

The full source archive SHA256 is
`fe18ab73ffd6bf440011957952afb674aa10a4fbcbdb2bf48a75c901f5c34d33`.
Native Linux build identity is `a4a43451b-isolated`; binary SHA256:

| Binary | SHA256 |
|---|---|
| efsd | `2da4f6896d673224cb4d49964a001bf0608f2f58595646c0ee6748925e62d37d` |
| efs-fuse | `10436531357bf21ed9920781f46747e6edc693b2519cf433f60ca45133a11a90` |
| efs-mgmt | `903cd31023d3ed46b2e8de702052e8f3c77b4b381fcb8fa56320085d52b59e83` |

## Environment and results

Owned fcstor013 fixture: x86_64 EPYC7402P, XFS on `/dev/md0`, no swap,
private libfuse3.16.2; three loopback TCP daemons with direct fragment I/O,
2GiB/member quota, 512MiB daemon and250MiB client/workload limits. Four mounts,
eight original background workers,20s warmup for the history comparison.
The original 300MiB truncate case retains180s; target deadlines stay15/75/15/15s.

| Gate | Exact source | Result |
|---|---|---|
| Original large-file history | 5a0ecccca | **FAIL:** truncate ENOTCONN in0.2s; client `Result=oom-kill`, status9, `MemoryMax=262144000`; subsequent four cases NOTRUN |
| Same history, first fix | b2a6111ee | truncate PASS1.9s; four cases PASS;72/72 background transactions PASS |
| Same history, final fix | a4a43451b | truncate PASS1.9s; four cases PASS;72/72 background transactions PASS; no guard failures, client exit0, no owned mounts |
| Linux native parser and allocator | a4a43451b | PASS |
| Actual250MiB /64MiB cgroups | a4a43451b | PASS; pool ceilings131072000 /33554432 bytes |
| Actual explicit overrides | a4a43451b | PASS;32/32/32MiB keeps96MiB;32MiB/1GiB/32MiB is capped to125MiB |
| Valgrind parser / allocator | a4a43451b | PASS; complete zero-error reports, no definitely lost bytes |
| LeakSanitizer attempt | b2a6111ee | **Unavailable/fatal**, retained; host `ptrace_scope=2` unchanged. Not a leak PASS |
| Full serial `make test-all` | a4a43451b | **FAILED/INCOMPLETE** after177.47s at `test_k136_create_capture.py`; remainder NOTRUN |

Final target runner wall times: concurrent creates0.4888s, many files1.1498s,
mtime0.7040s, name variants0.4467s. Check admission receipts/live cgroup samples
for caps: a retired systemd unit may report default/infinity values afterward.
The nine retained snapshots show a maximum sampled client memory of162279424
bytes and zero recorded max/oom events. Half-ceiling accounting is not a
whole-process RSS or shared-cgroup guarantee.

The full-suite error is an extracted `create_file_batch` call missing target
arguments. That test and `src/meta/meta_apply/create.c` are byte-identical
between5a0ecccca and a4a43451b: this is inherited, not a cgroup regression.
Existing devel repairs5331f4c3d/96bb43e15 plus96830d044 address it. No duplicate
issue or unrelated product fix was added. The run had no guard failures and
no remaining mounts. Full integration qualification needs the repaired harness.

## Separate timeout investigation

On exact5a0, unloaded and short loaded controls passed all four cases. A300s
warmup/four-mount/eight-worker control also passed, with816/816 background
transactions and no memory-limit events. These single-host controls did not
reproduce the distributed VM failures.

A diagnostic shim adds16ms **before every real** daemon fsync/fdatasync,
preserving calls/results/barriers. This models an older VM observation,
not current VM measurements. With no load all four cases passed. With eight
workers, the first run reproduced the create timeout, then stopped on a
conflated `store bound/inspection` guard receipt; later cases were interrupted
or NOTRUN. Post-cleanup usage86237184 bytes does not prove the earlier cause.
That original receipt cannot distinguish threshold crossing from inspection
failure and remains unresolved.

A fresh diagnostic retained inspection rc/stdout/stderr. It completed without
guard failures: creates and mtime each **FAILed at15s**, many files PASS74.6s,
names PASS13.0s. All three daemon shim receipts report zero syscall errors.
A separate baseline80-append timing diagnostic then completed all monotonicity
checks in20.174s: context-close13.029s, open4.941s, stat1.233s, buffered
write0.000113s. Its60s diagnostic bound does not replace the15s gate.
Context-close includes buffer flush and context exit. This supports a
publication/metadata latency mechanism in the synthetic model, not closure
of today's four VM timeout causes. No barrier or ReadIndex removal is justified.

## Reproduction and retention

Raw text evidence is retained on fcstor013 at
`/home/erbmi1/efs-artifacts/four-timeouts-20261122/`; compact local receipts are
at `/Users/mike/Documents/Codex/artifacts/four-timeouts-20261122/`.
Useful retained SHA256 identities:

- `candidate-frozen-history/result.json`: `08fa24061eb0160f508a0e4f9e4d731254ff71ca9319a20c82fd813b70f078e4`
- `full-a4a43451b/test-all.log`: `663d2b2cf22a291006b528003613b8a85b83932d78239f7641b6b626924fbbb5`
- `final-closure-a4.json`: `0999c9296ca652180d50228636c45a4123535a7aaeb57cd62ca9478e8ff712d5`

Relevant subdirectories: `baseline-history`, `candidate-history`,
`candidate-frozen-history`, `frozen-memory-gates`, `full-a4a43451b`,
`baseline-sync16ms-loaded`, `baseline-sync16ms-loaded-diagnostic`,
`baseline-mtime-attribution`. Failed stores remain under the corresponding
`/tmp/efs-four-timeouts-20261122/` directories for this OPEN investigation.

Exact host-side reproduction scripts:

- `scripts/evidence/cgroup-budget/frozen-history.py candidate-frozen-history`
- `scripts/evidence/cgroup-budget/memory-gates.py`
- `scripts/evidence/cgroup-budget/full-suite.py`
- `scripts/evidence/cgroup-budget/latency-control.py baseline-sync16ms-loaded-diagnostic`
- `scripts/evidence/cgroup-budget/mtime-attribution.py baseline-mtime-attribution`
- `scripts/evidence/cgroup-budget/sync-delay.c` (compile with
  `cc -shared -fPIC -O2 -pthread -ldl` to the owned `sync-delay.so`)

These preserve tested private paths and refuse existing outputs. Reserve an
unused host/path first; never aim them at a campaign cluster. Stage exact5a0
under `source`, exacta4a43451b under `qualification-a4a43451b`, and private
FUSE under `fuse-prefix`. Build products and `tests/test_buf_memory_limit`,
`tests/test_bufpool`, `tests/test_bufpool_cgroup`; use the private FUSE prefix
and owned TMPDIR. Ownership file `/tmp/efs-four-timeouts-20261122.lock/owner`
contains `four-timeouts-20261122-5a0`; a different existing owner is a refusal.
Invoke scripts with Python3 in bounded user services. The coordinator refreshes
`lease.json` (`allow_write:true`, `valid_until` Unix seconds) every20s with90s
expiry, withdrawing it when Mac free space is at/below100GiB. Host guards retain
5GiB data/1GiB OS free,200MiB MemAvailable and6GiB fixture-store bounds.
The full-suite service uses2GiB/200%CPU/1200s. Inspect result rows, raw logs,
unit admissions and checked process/mount cleanup; controller exit0 is not PASS.

Eighteen node stores from six successful retired fixtures were pruned after their PASS rows,
ownership, process and mount checks; `passed-store-prune.json` and each
`PRUNED.txt` record exact removals. Logs/results/admissions remain. Failed
fixtures and the active soak are excluded. Replaying pruned successful fixtures
requires regeneration from the recorded source and method.

## Limits

Inherited cgroup namespace roots containing `/..` remain explicitly unsupported:
a diagnostic is emitted and body allocations are refused, not a startup exit.
No claim covers hidden ancestors, v1 limits, runtime migration/limit changes,
sibling memory usage or complete process memory. Final-source full-suite and
distributed qualification remain incomplete; scoped Memcheck is not the whole
leak gate. The independent review's original findings are resolved, but its
native review is not live acceptance. Canonical graph rebuild/check passed
with existing unresolved-call/parser coverage gaps; graph edges are not tests.
