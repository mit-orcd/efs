# P3-J scoped Linux live evidence — November 27, 2026

Purpose: exercise the private leader-window producer on real Linux host paths,
and compare ticket correctness with the ordinary build. Supersedes only the
Linux NOTRUN portion of [the initial handoff](p3j-leader-producer-20261126.md).

| Gate | Verdict |
| --- | --- |
| Linux native, ASan+UBSan, TSan recorder/core controls; 17 tests | PASS |
| Ordinary and private daemon builds | PASS |
| Three-daemon mounted write, fsync, remount exact-byte smoke | PASS both builds |
| Complete private capture for mounted smoke | PASS, all three streams |
| K13 three-daemon ticket/crash/recovery correctness | PASS both builds |
| Complete K13 crash-run measurement | FAIL/incomplete; must not be used |
| Frozen P1; optimization A/B; full affected Stage2 including K14 | NOTRUN |
| Performance acceptance, full Stage3, soak | NOTRUN; soak remains stopped |

No admission optimization exists in this branch. Ordinary/private runs compare
instrumentation correctness only; no performance or batching benefit is claimed.
The frozen P1 matrix was not executed (MPI/IOR unavailable on this host); K13 is
one selected Stage2 test, not completion of the affected suite. K14 was not run.

## Identity and environment

Source: `bc6c8c0bc3e605325c226d8f49475af84b702905`, building on original handoff
commits `cf284e5d425c0377c817e20d0444cf1beb676254` and
`6e09dde827855ace6dd86de6d5bd62590b758b83`. Archive SHA256:
`607552b9decd11ed7ae27bc5f7eb5691781621ee73e60807cc9f1cad7e22622c`.
Every archived source file verified against p3j-archive.json before materializing.
Generated source token: `30c0431695a7fc9b1f209a1183044c773159787f64024b1baf78627a1cdac62c`.
Normal product source/public headers unchanged. Post-run build.py correction
selects the short build label automatically; that wrapper change is not claimed
as the tested source. The successful live rebuild passed that label explicitly.

intel1, maik account, 8 CPUs, 15 GiB RAM, ~13 GiB available before work,
~824 GiB home free; GCC 14.3.1, Python 3.12.15, fuse3 3.16.2, libibverbs
1.15.61.0. Three local daemons, TCP, O_DIRECT stores, buffered POSIX/FUSE client,
4 GiB quota/member. No other host or reserved live port used. Task source/stores:
`/home/maik/efs-p3j-live-20261127-bc6c8c0bc`. Artifact directory:
`intel1:/home/maik/efs-artifacts/p3j-live-20261127-bc6c8c0bc`.

Binary SHA256:

- Ordinary efsd: `37f6dd1c897d641c655ee73cea936374eddd3c6b9dbf9f3bd9d5ba14604fbfe0`.
- Shared efs-fuse: `5434950d869f31d78a26ab9518695a3c3c294792eaa20f2ac5b6a831b6a8e55b`.
- Shared efs-mgmt: `5525e3176b4a6ee1952fefa3dab64bf9a61a37ac5becbb1dfa1a0ff55b0356cc`.
- Corrected private efsd: `a1c74a7d44ce930ecbc5c76923254cb82845ae3d67a5be0093b48db3c15c1b0a`.

Corrected private build label `bc6c8c0bc3e6-p3j`, build time
`2026-11-27T15:29:29Z`; full commit remains in the external manifest.

## Results and retained failures

Mounted smoke: two concurrent writers, one 2 MiB block each, fsync/close and
fresh client remount. Launcher sets EFS_TRANSPORT=tcp, EFS_BUF_BUDGET_TRACE=1
and EFS_DCACHE_HARD_BYTES=268435456 (256 MiB); no admission pressure or K170
scratch exhaustion was demonstrated. Ports 19360–19362 ordinary, 19370–19372 private. Exact
4 MiB recovered; all daemon/mount exits zero and cleanup reports empty.
Capture PIDs 803598, 803627, 803629 have zero dropped/active terminal counts.
Each observes the same 182 committed entries; do not sum replica counts.
Leader streams account for 2 MiB admitted logical object bytes each, 102/78
proposals and 6/8 singleton windows respectively. Modeled entries remain 6/8:
no eligible coalescing benefit. No retries or leader-change request observed in
this tiny smoke. Ratios are per stream, not phase-aligned cluster metrics.

Initial private formation FAIL: a manually supplied full 40-character commit
plus `-private-p3j` exceeded the 48-byte HELLO build field and peers rejected the
truncated identity. Initial private binary SHA256
`1920abe9822ef063432247cc2e03cdfa9fd32d76e21c0d584ccafe06ef8713ef`.
Stopped only owned driver PID 802384 after verifying its command; its finally
closed all three daemons. Empty initial captures do not count as live success.
Rebuild with short label succeeded without product-source changes. Both attempts
and logs are retained; build.py now emits the short label by default.

K13 (ports 19380–19382, sequential ordinary/private, 1800-second deadline each):
seven warm files, 20 unflushed deletes, overwrite; same/cross-group admission,
PUT and REPORT lost-reply retries, collision/wrong-bytes refusal; W88 folded-span
replay; leader SIGKILL during a 256 MiB stream (64 MiB already fsynced), restart;
4 MiB degraded writes and 32 rebuilt marks, different-member loss; all-daemon
cold crash/restart; fences and stale/foreign-session replay refusal. Both runs
finish PASS, no wrong bytes or EIO in the stream checks, all tickets settled.
Linux test_put_ticket_batch.py and test_put_ticket_rpc.py also PASS.

K13 capture completeness is NOT established. Nine private daemon lifetimes are
listed in retained pids: four lack capture files (806468,806501,807439,807555).
Graceful follower 806515 has a valid zero-denominator stream; four restart
streams (807315,807902,807947,807987) refuse reduction with missing committed
prefix (restore/snapshot/observation gap). These are expected restrictions of
this graceful-exit, full-prefix recorder, not grounds to discard failed evidence
or claim a complete crash-run denominator. No crash-run batching metric issued.

## Reproduction and retention

Exact historical launch scripts are committed as:

- `scripts/evidence/p3j/linux-20261127/remote-build.sh`: includes the initial overlong label.
- `scripts/evidence/p3j/linux-20261127/remote-live.sh`: includes the failed attempt.
- `scripts/evidence/p3j/linux-20261127/remote-rebuild.sh`: successful label and mounted smoke.
- `scripts/evidence/p3j/linux-20261127/remote-k13.sh`: both K13 variants and reducers.

These scripts preserve the historical attempts and their individual `.exit`
receipts; successful shell completion alone is not a passing gate. Inspect each
control/build/launch exit receipt and reduction result, including expected refusals.

Prerequisites: exclusive idle Linux host, toolchain/make/Python3, fuse3 development
files and /dev/fuse access, libibverbs development files, timeout, free ports
19360–19382, sufficient home storage; no MPI required for these scoped tests.

Create fresh task/evidence directories, export the exact source via `git archive
bc6c8c0bc3e605325c226d8f49475af84b702905`, and provide p3j-archive.json with the
full source commit, archive SHA256 and SHA256 mapping of all extracted tracked
files, as specified in the private producer README. Do not copy Git history.
The scripts set R/A to the historical paths; use new exclusive paths for a rerun.
Run native/control sanitizers and builds first. To reproduce success directly,
use the corrected short EFS_GIT_ID and capture-v2 prefix during private build,
then run the mounted.py command from remote-rebuild.sh and remote-k13.sh.
Build timeout is 600 seconds with make -j2. Mounted smoke uses its existing
bounded Cell cleanup; K13 uses its existing finally plus explicit 1800s alarm.
Inspect individual .exit files, case.json, logs and reducer failures: the session
script exit alone does not imply every capture passed. Reduce each stream with
`reduce.py CAPTURE --manifest PRIVATE/p3j-source.json`.

Retain text logs, pids, manifests, hashes and payload-free capture JSON outside
Git. Local copy: chat work/linux-live/remote-evidence.tar.gz SHA256
`9e7e32ed12b049a38f282b2204cfeba46b2b49b349881477965e21e07a058d28`. After independent no-process/no-mount verification, task source,
build trees, stores and generated payloads are pruned; remote PRUNED.txt records
the exact scope. Never use broad process killing or touch /data1, /data2, other
accounts or reserved ports. No push, devel merge or soak restart performed.

Local integration validation: 17 producer tests, 13 code-graph tests and four graph-label tests PASS;
canonical graph rebuilt with 24,587 nodes, 100,944 edges and eight known-bug
navigation checks PASS. Coverage gaps remain: protocol.h parser warning,
91 symbol-free files and 3,270 unresolved calls; graph links are not runtime proof.
