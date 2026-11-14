# Sustained-write metrics overhead — November 13, 2026

User-requested follow-up to [the end-to-end comparison](metrics-e2e-20261113.md),
related to W113. Purpose: resolve the short-write measurement uncertainty in all
four phase-metrics modes. No release gate changes or push. Runtime is unchanged
`e2c914ea2`; binaries and dedicated ARM64 VM are identical to that comparison.

## Method

`tests/live/metrics_e2e.py --profile write --write-passes 32 --leader 1 --blocks 8`
uses three normal TCP/O_DIRECT members, 2 GiB quotas, two FUSE mounts and four
application threads. Both metadata leaders stay on member 1, checked by all
members' views and transition counts before/after timing. I/O counters stay on;
phase collection is off/counters/sampled/full, with the one-second reporter
active in enabled modes. Mode order is the same balanced Williams design.

After untimed initial writes, four workers overwrite their own 16 MiB files
32 times with distinct precomputed pass patterns, fsyncing after every pass:
2 GiB application writes and 128 fsync calls per arm. Final exact 64 MiB
verification through the independent client is outside timing. This is sustained
overwrite/fsync, explicitly distinct from the prior short create/write phase;
results are not pooled. Patterns are allocated before timing. Retained samples
include both write and fsync latency; their mixed percentile is not a single-op
SLO. End-to-end elapsed time and summed owned-process CPU are compared by block.

Every arm must pass data, topology, telemetry-capacity, process-exit and unmount
checks. No exclusion or retry in place. Investigation trigger remains >5% median
paired elapsed/CPU increase; uncertainty and all original results are retained.
Production-wide bounds cannot be inferred from one shared-host VM.

## Original pilot

New exclusive source/log/launch root `/data/r19/metrics-write-20261113-v1`;
fixture `/data/r19/metrics-e2e-20261113-v2/volume/write-pilot-v1`. Original once-only
off-mode pilot checks duration and storage growth before choosing campaign size.
Driver SHA256 `f7611232daabf5661d8f7f4a34cedab2a5d9098974e6e8c9f2af4a23454931d0`.
No prior evidence was changed; all raw stores/logs/samples remain on the VM.
Pilot PASS: 26.186 s elapsed, 26.202 process CPU seconds, 2 GiB written,
128 fsyncs, final 64 MiB verified, all five exits zero and no mounts. Retained
fixture size 260 MiB. It is a sizing pilot and excluded from mode comparisons.

The new once-only 32-arm campaign is at
`/data/r19/metrics-e2e-20261113-v2/volume/write-controlled-v1`; launcher receipt
and log remain in the source root above. Same exact driver and binaries.
V1 closed after 21 passing arms. Arm 22, block 5 sampled, failed before timing:
node 1 refused its 2 GiB quota against the unchanged safe maximum 1.97 GiB.
The harness interrupted its worker after the daemon death; final receipt has
no phases, daemon exits 1/0/0, no mounts or surviving EFS processes. This is an
incomplete campaign, not an overhead verdict; all fixtures/logs are retained.

## Capacity correction and fresh comparison

The dedicated existing XFS image was grown from 64 to 96 GiB using preallocated
space, loop-device resize and XFS online growth, with no EFS workload active.
No evidence files were removed or overwritten and no EFS policy changed.
Capacity receipt/log: `/data/r19/metrics-write-20261113-v2/capacity.json` and
`capacity.log`. Available bytes grew from 16,146,333,696 to 49,848,008,704;
filesystem size 103,012,106,240 bytes. This corrects infrastructure capacity,
not the runtime. All four modes in the new campaign share the enlarged volume;
v1 and v2 results are not pooled.

Fresh once-only campaign fixtures:
`/data/r19/metrics-e2e-20261113-v2/volume/write-controlled-v2`;
launch/log root `/data/r19/metrics-write-20261113-v2`. The frozen driver and
normal binaries are unchanged, with the same eight balanced blocks, passes,
quotas, leader checks and verification. All 32 arms completed PASS, with clean
process exits/no mounts and no surviving EFS workload.

V2 report SHA256 `48146424a8e9fa22db24ca87358b5a30034706441e84d5872062fac8b4a73a9c`,
reader SHA256 `100aeaed2a561871d6b88f815423c88ef275f24bc4b2a5b005a32cf2d29b8f49`.
Report is exclusive `comparison.json` in the v2 launch root and binds every
original result hash. Off median elapsed 19.508 s (16.986–23.603), CPU 22.728 s.
Paired median elapsed: counters -5.05%, sampled +4.79%, full +4.50%; exploratory
95% intervals [-15.33,+16.27], [-7.59,+31.88], [-4.62,+17.99] percent respectively.
CPU changes +0.94%, -0.85%, +0.50%, intervals [-1.83,+3.47], [-2.82,+5.49],
[-0.37,+4.66]. CPU uncertainty narrowed, but wall-time uncertainty did not:
these results alone do not resolve a less-than-5% elapsed-cost bound.

## Fourfold longer follow-up

Fresh exclusive launch/log root `/data/r19/metrics-write-20261113-v3`, fixtures
`/data/r19/metrics-e2e-20261113-v2/volume/write-controlled-v3`. Same frozen driver
and normal binaries, enlarged volume, eight balanced blocks and all checks;
only `--write-passes 128` changes exposure to 8 GiB writes and 512 fsyncs per
arm. Final verified footprint remains 64 MiB. Initial available bytes
40,277,680,128. Patterns are precomputed outside timing, bounded at 128 MiB.
No original work is repeated in place or pooled across workload sizes. This
follow-up was chosen because v2 wall-time intervals remained broad, not because
of a failed correctness gate.

Longer arms retained more space than the 32-pass sizing pilot predicted. After
exactly three complete balanced blocks (12 PASS arms), only the original
launcher was held while its last child finished. All five EFS processes were
confirmed gone before capacity work. Original result hashes were recorded;
none changed. The dedicated image grew 96→144 GiB, adding 48 GiB preallocated
space with loop/XFS growth. Available bytes 24,295,546,880→74,848,059,392;
filesystem size 154,551,713,792. The same launcher resumed at block 3; no arm
was duplicated, interrupted, removed or overwritten. Receipts/scripts/logs:
`capacity-hold*` and `capacity-extension*` in the v3 launch root.

The capacity change is a declared block-level nuisance variable: all four modes
within a block share capacity, but blocks 0–2 and 3–7 use different filesystem
sizes. Report every paired block and compare both segments; do not silently
pool arm times or exclude a segment. No EFS quota, reserve, durability or metrics
setting changed.

## Host-capacity interruption — open

At the last successful status read, blocks 0–3 (16 arms) and block 4 off
(17th arm) had passed; block 4 counters was active. Subsequent SSH connections
to the original VM timed out during banner exchange. Read-only host inspection
found the Mac APFS data volume 100% full with only 162–164 MiB available. Owned
QEMU PID 54366 remained present (state Ss, zero reported CPU); no new guest
console error was printed. Guest completion/cleanup is UNKNOWN. Do not assume
the launcher or its child closed, and do not duplicate or relaunch them.

The guest's preallocation/reserve checks did not reserve underlying qcow2/APFS
physical capacity. This is an infrastructure preflight gap: future work must
check physical host headroom as well as guest filesystem/quota headroom.
No VM image, store, log, result or unrelated file was removed. No process was
killed, VM reset or push performed. The user was asked to free at least 50 GiB
outside the retained evidence before read-only inspection/recovery can proceed.

The interrupted in-flight timing cannot establish metrics overhead. Preserve
its eventual receipt and annotate the host-capacity interruption, even if the
worker later reports PASS. Do not silently exclude it to manufacture a complete
performance verdict. V2's completed result remains valid but wall-time uncertainty
is still open. V3 is not a completed comparison; no runtime optimization or
performance PASS is claimed. Repository graph/docs validation and commit are
pending adequate host space; lightweight report regression tests may run safely.


## User-directed retention change and cleanup

The user subsequently requested removal of bulky raw files and VM extras,
superseding the earlier blanket retention preference. Closed R18 raw fixtures
and the inactive R19 bootstrap VM were pruned with inventories. The main metrics/
R19 VM was booted for compact receipt extraction and then cleanly shut down;
no benchmark was resumed. Its 17 completed extended-arm receipts were recovered.
Compact archive and verified manifest:
`/Users/mike/Documents/Codex/2026-11-14/vm-cleanup/compact-receipts.tar.gz`,
SHA256 `efb3b40b3cf366007153b9bb30cad6fbfaecc2ecba1358410e1d90e05319034d`.
2,292 records, 5,072,227 uncompressed bytes, 802,564 compressed bytes.
The user explicitly approved deletion of the retired VM images on November 13
(America/New_York). All three images were removed after confirming no open
handles and re-verifying the compact archive: 730,589,691,904 allocated bytes
removed, host free space approximately 46→726 GiB. Historical guest raw paths
are now pruned; compact receipts and reproduction records remain. Do not relaunch
the retired VM or count the interrupted comparison as complete. Future retention
should use compact results and reproduction instructions, not blanket raw-store
preservation. Full cleanup ledger: `README.md` beside the compact archive.

## Completed bounded follow-up

The [fresh bounded comparison](metrics-bounded-20261113.md) completed all 32
four-mode arms, with no repeatable >5% elapsed/CPU regression. It supersedes
the open measurement task above without converting the interrupted campaigns
into passes. Raw arm fixtures and the new temporary VM were removed; only
compact receipts/results remain.
