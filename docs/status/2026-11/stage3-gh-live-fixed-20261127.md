# Stage3 G/H isolated live capture fixes

Verdict: **PASS bounded live TCP/FUSE G and H validation**, following the
[retained failed attempts](stage3-gh-live-xorinox-20261127.md). This is capture
correctness for the supplied roster and workload, not P3 performance acceptance.
Frozen P1 repetitions/topologies, private A/B, measured observer overhead,
affected Stage2, full K13/K14 and K1 qualification, TSan, scheduler traces,
RDMA, leader change/slow follower and P4 remain **NOTRUN**. No soak restart,
shared checkout change, normal product-source change, or push.

## Fixes and contract

The [private hooks](../../../scripts/evidence/stage3/gh/h_hooks.py) and
[observer](../../../scripts/evidence/stage3/gh/correlate.c) now record H schema 2.
The [full contract](../../../scripts/evidence/stage3/gh/H-CORRELATION.md) describes
its bounds and limitations.

- G preserves zero-term verdict waits as `term_constraint=unspecified`;
  committed callbacks still require nonzero terms. H separately records
  index-only completions; a term is never inferred from a neighboring callback.
  An affected file stays incomplete unless an exact proposal in the causal
  subtree accounts for the completion.
- Request digests include explicit per-connection send/dispatch frame ordinals,
  directed endpoints, type and bytes. Linux SO_COOKIE plus socket inode/device
  detects lifetime reuse. Overlapping sends, ambiguous identities and a full
  fixed 4,096-stream table fail closed. This uses the existing serialized
  request stream; there is no protocol change or post-hoc time/order pairing.
- Reply waits consume the request identity pending on that socket, including
  dedicated PUT, segment and status reply receivers. A thread's last send
  cannot identify replies when several sockets are outstanding. Declarations,
  inbound server reads and unscoped background receive waits are excluded.
- Async publication has its own scope. Mere overlap with fsync is not a
  dependency. When the foreground actually waits on publication, the exact
  publisher owner is retained under `dirty_mu`, with the original timed
  condition wait and result. Other unsupported foreground overlap still refuses.
- The analysis budget is now **32,768 events**, with **16 MiB aggregate input
  checked before parsing**, 1,024 waits, 128 dependencies and depth 64. The old
  8,192 limit rejected ordinary variable startup traffic. Tests exercise the
  new exact boundary, one event beyond it, and aggregate byte overflow. Old
  rejected captures were not trimmed or relabelled as passing runs.

H native controls require Linux SO_COOKIE; macOS skips them rather than using
an unverifiable socket-lifetime identity. G controls remain portable. Receive
call duration is not scheduler sleep; PUT readiness polling is not included.
RELEASE remains lifecycle evidence and is excluded from foreground waited rounds.

## Exact tested build and environment

Final run `gh-live-20261127-b5`, source
`8a4cec2e37e400cdee7c6d68e285a12d79674e3d`, source binding
`d65a610b2c0874f0dcbf15c955eb0f5a20ca449123087fc4aa78ad1a9549d928`.
The clean Git archive is SHA-256
`db9f692d01f699c43518b742b43a4bbfcb7e1401561def8cc660f4785d424774`.
The manifest also hashes every transformed unit, configuration and support file.

| Binary | SHA-256 |
| --- | --- |
| efsd | `4b987a4719068eeea01124f922e1ab704e2ce7994c695ea125f40799ab18a515` |
| efs-fuse | `7968210760c1bfdaa9930cdc6d5cc07b742d1cf05f04efed8be14185728a18a4` |
| efs-mgmt | `05d9063d902e8ed4edb9dde75e5a618916ac86649e87ddd6755e36d7fb1eb2ef` |

`xorinox`, `efs` account, 16 logical CPUs, 61,805 MiB RAM, GCC 14.3.1,
Python 3.12.15, FUSE 3.16.2, libibverbs 1.15.61.0. Three members on one physical
host, loopback TCP ports 28470–28472, 1 GiB quota/member, two writers/member,
discovery off, otherwise default features. One foreground `-f` FUSE client,
buffered application I/O, private NVMe-backed stores on `/data1`. No transport,
feature, protocol, timeout or algorithm change in the normal product sources.

## Results

Two sequential 4 KiB files: create/write/fsync/close and exact warm readback
PASS. Independent management LOOKUP established `(export,inode,generation)`;
runner PIDs established all eight participants, including management helpers.
All three daemons and the client exited 0 with orderly shutdown. The normal
initial NOT_PRIMARY formation retry is retained. This is not K1 qualification.

| FileID | Unique committed entries | Foreground-request-awaited entries | Lifecycle |
| --- | ---: | ---: | --- |
| `(1,4097,1)` | 9 | 6 | complete |
| `(1,8193,1)` | 7 | 4 | complete |

G and H independently report **29** unique committed entries; **13** remain
unassigned to these files. H has **10,326** events, **197** recorded waits,
1,615,817 input bytes, zero loss/incomplete terminals, zero unlinked inbound
requests, zero unbound file scopes and zero accepted proposals missing commits.
G retains two index-only waits. H retains two index-only completions; one
background completion remains unresolved and is not assigned to either file.
Both files retain an intermediate CREATE `EFS_ERR_BUSY (-13)` probe result;
they subsequently complete successfully. These errors were not erased.

The live writer waits were reply calls (15 and 10 respectively). Timed
publication and cross-thread job-completion waits are exercised by native
controls, not claimed as exercised by this particular live run. Per-file
histograms can share entries and must not be summed as a global census.

- Linux H controls: **16 PASS**, 2.670 s; includes identical repeated requests,
  two outstanding sockets, missing completion owners, real timed publication
  waits, record loss, overflow, source/roster conflicts and the budget boundary.
- Same 16 controls with ASan/UBSan: **PASS**, 6.552 s.
- Linux G controls: **9 PASS**, including term-zero waits versus invalid
  term-zero committed callbacks. Local G controls also pass.
- `/usr/bin/time -v` reports 107,528 KiB maximum resident size for the complete
  native control command (including compilation); this is not production
  observer overhead or a performance comparison.

## Reproduction

Check out the exact source above. Use new session/output/source directories;
never reuse the recorded run's prefix. Requirements: GCC, Python, FUSE >=3.12,
libibverbs, Linux SO_COOKIE, writable FUSE device and enough filesystem headroom.
Use [prepare.py](../../../scripts/evidence/stage3/gh/prepare.py) to create a
fresh archive with the intended evidence prefix, create the remote evidence
directory, copy its manifest there, then run:

```sh
timeout 240s make -C /tmp/efs-gh-live-20261127-b5 -j4 \
  efsd efs-fuse efs-mgmt EFS_GIT_ID=gh-live-20261127-b5
timeout 360s python3 /tmp/efs-gh-live-20261127-b5/scripts/evidence/stage3/gh/live.py \
  --source /tmp/efs-gh-live-20261127-b5 \
  --evidence /data1/efs/evidence/gh-live-20261127-b5 --port 28470
python3 scripts/evidence/stage3/gh/correlate.py \
  --manifest /data1/efs/evidence/gh-live-20261127-b5/h-roster.json \
  /data1/efs/evidence/gh-live-20261127-b5/server.h.*.jsonl
python3 scripts/evidence/stage3/gh/reduce.py \
  --session gh-live-20261127-b5 \
  --source d65a610b2c0874f0dcbf15c955eb0f5a20ca449123087fc4aa78ad1a9549d928 \
  /data1/efs/evidence/gh-live-20261127-b5/server.[0-9]*.jsonl
```

Use the new manifest's binding/session for a new archive. The [runner](../../../scripts/evidence/stage3/gh/live.py)
records argv, independent roster/FileIDs and exit codes; its deadline/cleanup
contract is unchanged from the first live page. Native controls run in an
**unmodified source archive**, not the generated instrumented archive:
`timeout 60s python3 tests/test_stage3_h_correlation.py` and
`timeout 60s python3 tests/test_stage3_gh_capture.py`. Sanitizer command:
`EFS_TEST_CFLAGS='-O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer' timeout 90s python3 tests/test_stage3_h_correlation.py`.

## Preserved attempts and cleanup

| Attempt | Source | Original outcome |
| --- | --- | --- |
| a1/a2 | `e97ef6b45` | Original headroom and G/H capture failures preserved unchanged |
| b1 | `26842e291` | G PASS; H rejected thread-last-send reply association |
| b2 | `ef6221088` | G PASS; H rejected background publication overlap |
| b3 | `2c920b00f` | Native loss-control reference-renumbering error; no build/live launch |
| b4 | `223239898` | G PASS; H rejected 10,360 events at the then-current 8,192 bound |
| b5 | `8a4cec2e3` | Native/sanitizer controls, build/workload and strict G/H reductions PASS |

Raw evidence remains at `xorinox:/data1/efs/evidence/gh-live-20261127-{a1,a2,b1,b2,b3,b4,b5}`.
Local mirrors are the chat's `work/live-*` directories under
`/Users/mike/Documents/Codex/2026-11-26/efs-stage3-gh-live-producer-20261126`.
Original failure logs and reducer errors remain alongside exact manifests,
commands, source/binary hashes and full captures. No raw artifacts are committed.
After verifying no task process or mount remains, private stores, build trees
and transfer archives are pruned; each new evidence directory records this in
`PRUNED.txt`. Text captures, exact reducers and runner remain reproducible from
the cited commits. Local sandbox bind denial and unsupported macOS socket
identity attempts are also retained under `work/node-readiness`.
