# Four-session review of rename ACKs and publication validation

**Verdict.** PASS for the four functional rename arms and clean attribute checks. ACK timing attribution is partial. K271's unconditional scan removal failed the earlier error/replay comparison. The callback-only experiment passed its normal-input comparison; an end-to-end speedup is unmeasured. Release qualification was not run.

| Sol contribution | Finding | Tracking |
|---|---|---|
| ORCD coordinator | One- and eight-worker rename runs passed; the original four daemons, primary mount and full 2+1 protection survived. | [K275](../../docs/status/k/K275.md) |
| Independent ACK replay and clean attribute controls | Queue-related delay appears on different hosts by route. Clean mtime has a measured decision cost; the dirty timestamp barrier remains unobserved. | [K279](../../docs/status/k/K279.md), [K277](../../docs/status/k/K277.md) |
| Write investigation | Checking the transaction owner before parsing a foreign record saves up to about 1.6 ns per visit in the isolated median comparison. | [K271](../../docs/status/k/K271.md) |
| Independent publication safety review | Keep both physical walks and their error order. The existing local differential covers commit, abort and repeated RESOLVE. The read prototype remains parked after its earlier boundary regression. | [K271](../../docs/status/k/K271.md), [K278](../../docs/status/k/K278.md) |

## ORCD rename

Four RDMA servers, fcstor007–010, port 1981, stock durable 2+1, server source `1f28b0e28c149fcf8c2d80ca672ef11fa97e82ed`, daemon ELF build ID `96fa654f1b152dbfb89690fd70186c3115c1a00c`. The fstor007 bench build ID was `dfcc2a5fb3a9497b322d47bbf8feb4d5976254e2`. This was a direct metadata workload; it used a fresh namespace on the existing cluster. The primary 1 MiB mount remained running.

For each worker count (1 and 8), run the command below once untraced and once with a bounded, PID-scoped observer on the four servers. Set BENCH to the pinned binary and use a fresh numeric RUN_ID on every invocation. Require 512 successful same-directory renames per arm. Stock/traced elapsed seconds were 1.129/1.369 at one worker and 0.406/0.475 at eight. Differences include observer cost and run variability.

```sh
timeout -k 10 250 "$BENCH" 172.16.223.61:1981 --meta --phases rename \
  --files 256 --dirs 32 --workers "$WORKERS" --id "$RUN_ID"
```

Start with the 64-rename smoke (32 files). The original online gate missed all ACK chains because the observer read its clock twice on entry. Offline replay recovered four by pairing each return with a unique invocation on the same host, method and thread. In the full arms, trace the DECIDE group, term and exact index through a covering commit and its necessary acknowledging peer. Match physical send/receive and persistence only when the header and occurrence are unique. Compute all elapsed intervals on one host. Subtract the nested follower service from the leader's send-to-ingress interval to obtain a residual that includes transport and unobserved endpoint work. Detach the observers, release the fixture lock and verify the original daemons, roles, protection and mount.

One worker yielded zero complete cross-host chains. Eight workers yielded 40/256 on fcstor007 and 83/256 on fcstor008 among retained events. Event caps and repeated ACK fingerprints limit extrapolation. The strongest selected route, fcstor008 leader and fcstor010 follower, had neither a reported cap nor explicit loss at either endpoint. Its 74 operations shared 47 commits and 47 persistence batches. Operation-weighted median/p95 leader ingress-to-decode was 915/2,993 µs. Follower persistence was 221/385 µs, including fdatasync at 217/380 µs, and the round-trip residual was 33/44 µs. [K275](../../docs/status/k/K275.md) gives the separate, broader leader-local comparison. [K276](../../docs/status/k/K276.md) still lacks a live joined rename row count.

## Publication and attributes

Reproduce the K271 callback measurement with an EFS checkout containing devel `cf3d54f97fc799a76237d3f09011e49374bdf5e5`, Git, Python 3 and a C11 compiler. Run from the repo root with a new output path. The original used Apple clang 21 on arm64, -O3 without LTO. Both implementations run over the same inputs. Check selected keys, order and payload bytes across all mixtures before timing 19 alternating pairs. The real store, iteration, mutation and disk sync are outside this microbenchmark.

```sh
bash scripts/evidence/k271/owner-comparison/run-owner-bench.sh "$PWD" "$NEW_OUTPUT_DIR"
```

[K271](../../docs/status/k/K271.md) gives the measured savings and the missing live denominator. For timestamps, repeat the [clean attribute recipe](orcd-latency-20261208.md) with separate chmod, atime-only and mtime-only arms, 384 fresh files each, eight workers and an independent mounted reader. Verify exact peer attributes and record whether an unpublished mapping was present on the same inode at the timestamp barrier. [K277](../../docs/status/k/K277.md) records the direct-route result and the commit-trace cap.

External evidence identifiers under `orcd-parallel-hotpaths-20261208`: coordinator `rename/pass8/findings.md`, independent `audit/rename-pass8/full-audit.md` (SHA-256 `bb7d3001b92bcc2295dee3a612673e4a145408bd6de66258ed7f02afed0ffb1a`), `audit/rename-pass8/route-008-010.md`, `attributes/pass4/fresh-verified-findings.md`, `audit/pass8/findings.md`, and `write/pass8/owner-bench.csv` (SHA-256 `2973d1d1afabf6fcb82595b6128f0cf77adb00fdbe660545dd6b99a384baa2bf`).
