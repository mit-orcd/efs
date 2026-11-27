# G/H integration with current devel

Verdict: **PASS scoped integration checks and bounded live TCP/FUSE capture**.
This permits merging the observation tooling into local devel; it is not P3
performance acceptance. Original failed evidence and all remaining NOTRUN gates
in [the prior result](stage3-gh-live-fixed-20261127.md) remain unchanged.
No push or soak restart.

## Integration and exact identity

Initial devel base `e712d5127b4058e04c0b60d48c523b1f454ab8ac` merged with
G/H tip `ef1cec8dc` as tested candidate
`404a5da9f0cb4ba8b639567558efb92b52806dbb`. Product sources had no conflicts;
G/H changes only private generated archives. Current devel changes to
`src/client/inode_rpc.c`, `src/client/write.c` and `src/server/raft_host.c`
were retained and their instrumented forms built and exercised below.
Generated architecture and graph conflicts were resolved by canonical rebuild.

During validation devel advanced to
`99d70f78a6be06a3282699ee9a654a343336bef5` (wave 134). That delta contains
soak documentation, generated files and `scripts/evidence/s8/detail.py` only.
It is integrated without changes to the tested product, G/H scripts, headers or
build rules. Documentation and graph checks are repeated on the combined tree.
The final evidence and test-budget descriptions do not alter tested code.

Run `gh-integrate-20261127-c1`, source binding
`a8e6165972894b25d9f0af0bd6a1a5e34ebb71ec3ff32960e74ff4485c055912`,
clean source archive SHA-256
`6bc8534e0f4d1592d48834ae1877db8bc75a77f9784315aad3a792cc0db8571e`.
All transformed source hashes were verified against the manifest after the run.

| Binary | SHA-256 |
| --- | --- |
| efsd | `8ac0a488364b9cd6e620a2c6d70dcc4c31a65faefe9dd6c2d12a5ab89913252a` |
| efs-fuse | `7920d0f265b6e09fb90ca74ca780c131243c81dd8e16ac4e64953a05f80bb08e` |
| efs-mgmt | `64f37e30b1df8ce5d7c305994fbaa99c6806fb3330ca632af86fb349c7211367` |

## Environment and results

xorinox, efs account, Linux 6.12.0-211.67.1.el10_2.x86_64, 16 logical CPUs,
61,805 MiB RAM, GCC 14.3.1, Python 3.12.15, FUSE 3.16.2 and libibverbs 1.15.61.0.
Three loopback TCP members on one host, ports 28470–28472, 1 GiB quota/member,
two writers/member, discovery off, otherwise defaults. Private /data1 stores,
one foreground FUSE client; two sequential buffered 4 KiB files.

- Full generated `efsd`, `efs-fuse`, `efs-mgmt` build PASS.
- Linux H native controls: 16 PASS, 4.585 s; same controls under ASan/UBSan:
  16 PASS, 9.234 s. Linux G controls: 9 PASS, 0.223 s.
- Local G (9), measurement (9), round phases (4), tiny-ticket fixture and
  TMPDIR hygiene checks PASS. Documentation checks and canonical graph tests PASS.
- Live create/write/fsync/close and exact warm readback PASS; independent
  management LOOKUP and runner PIDs establish file identities and eight participants.
  Three daemons and FUSE exit 0; initial NOT_PRIMARY formation retry retained.
- Strict G/H reductions both PASS and agree on **28** unique committed entries;
  **12** are unassigned to these files. H has 7,146 records / 1,114,364 bytes,
  zero lost/incomplete terminals, zero unlinked requests or unbound scopes,
  zero accepted proposals without observed commits, and zero index-only completions.

| FileID | Committed entries | Foreground-request-awaited entries | Lifecycle |
| --- | ---: | ---: | --- |
| (1,4097,1) | 9 | 6 | complete |
| (1,8193,1) | 7 | 4 | complete |

Both intermediate CREATE BUSY (-13) probes remain visible. Actual live writer
waits are reply calls (13 and 10); native controls cover timed publication and
cross-thread completion waits. No scheduler sleep claim; RELEASE excluded from
foreground waited rounds. Per-file counts are not additive global totals.

## Reproduction and evidence

Follow [the committed preparation and runner method](stage3-gh-live-fixed-20261127.md#reproduction)
at the exact tested commit, substituting a fresh session and paths. Prerequisites:
Linux SO_COOKIE, GCC, Python, FUSE >=3.12, libibverbs, writable FUSE device and
quota headroom. For this run preparation was:

```sh
python3 scripts/evidence/stage3/gh/prepare.py \
  --out /tmp/efs-gh-integrate-20261127-c1 \
  --session gh-integrate-20261127-c1 \
  --output-prefix /data1/efs/evidence/gh-integrate-20261127-c1/server
```

Native tests run from an uninstrumented archive with 60 s deadlines, sanitizer
controls with 90 s. Build: `timeout 240s make -C /tmp/efs-gh-integrate-20261127-c1
-j4 efsd efs-fuse efs-mgmt EFS_GIT_ID=gh-integrate-20261127-c1`.
Runner: `timeout 360s python3 /tmp/efs-gh-integrate-20261127-c1/scripts/evidence/stage3/gh/live.py
--source /tmp/efs-gh-integrate-20261127-c1 --evidence /data1/efs/evidence/gh-integrate-20261127-c1 --port 28470`.
Run strict `correlate.py --manifest <evidence>/h-roster.json <evidence>/server.h.*.jsonl`
and `reduce.py --session gh-integrate-20261127-c1 --source <binding-above>
<evidence>/server.[0-9]*.jsonl`; both must exit 0 and report PASS.

Raw evidence: `xorinox:/data1/efs/evidence/gh-integrate-20261127-c1` and the chat's
`work/integration-validation/live-c1`. Manifest, binary hashes, logs, complete
captures and exact reducers/runner retained. Task runtime stores, generated build
and control trees and transfer archives pruned after verifying no task mounts
or executables remained; `PRUNED.txt` records cleanup. No raw evidence committed.
Original `gh-live-20261127-{a1,a2,b1,b2,b3,b4,b5}` evidence remains untouched.

Frozen P1 3/6/9 repetitions/topologies, private A/B, measured observer overhead,
affected Stage2, full K13/K14/K1 qualification, TSan, scheduler traces, RDMA,
leader change/slow follower, P3 performance acceptance and P4 remain **NOTRUN**.
G's standalone population coverage remains NOTRUN; H establishes only this
supplied roster. No broad release or performance qualification is inferred.
