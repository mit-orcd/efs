# Latest-devel VM 24-hour restart, November 22

Deployment/startup gates PASS; full24h acceptance RUNNING, not PASS.
User explicitly approved exact source/controller transfer, validation, needed merges
and a fresh VM soak. Devel is7bed2d6c8f567a0ab5666c75bbc3c81049b94825.
Normal binary and harness identity is08f70f62955a95ab5f14741da3462d860d71c45a.
Product and harness paths (`src include Makefile deps scripts/soak tests/posix`)
have no diff between these revisions; later changes are test/evidence/docs/graph.
No diagnostic or unqualified Stage3 experiment was included. No push.

Includes reviewed cgroup buffer-budget and SETTLE stack-frame repairs. See
[cgroup integration](cgroup-integration-20261122.md) for exact validation,
compiler identity, preserved failures and remaining qualification gates.
The efs3 normal build passed;10/11 affected checks initially passed. The original
stack gate failed because GCC15 emitted plain host_gc_expiry_pass instead of
.part.0. Narrow clone-name matching retains its existing22528-byte cap;
follow-up passed all6sources and rejected both oversized-stack mutants in22.946s
under the original30s gate. This is not a fresh full-suite qualification.
Local soak preparation11tests and startup13tests PASS.

Existing three Tart ARM64 Linux VMs efs1/2/3, TCP, default direct I/O,
2writer groups,2GiB/member quota,4FUSE mounts,8bounded workers,
100reused slots/clienthost,256KiB transactions. Full POSIX suite jobs1,
original per-case limits,1200s outer limit,every80minutes. Normal binaries.
Build: efs3,512MiB/zero swap,2CPU,serial make, bounded controller.
First controller failed before build on TSV header parsing; retained. Corrected
attempt built the same exact source. Initial staging read as efs was denied by
admin-owned0700 buildroot; reading as existing admin owner succeeded, no mode change.

Identity: mac-continuous-devel-24h-20261122-01.
Local: /Users/mike/Documents/Codex/efs-soak-devel-24h-20261122-01.
Remote: /data1/efs/evidence/mac-continuous-devel-24h-20261122-01.
Start1795406183.0841558 (Nov22 22:56:23 America/Bogota).
Full24h review1795492583.0841558 (Nov23 22:56:23 America/Bogota).
Continuous deleting/reusing mode continues after separate24h review.

Binary SHA256:
- efsd:73819a0a620ceb148f246aa220f76242a84a20aa55beffb3ab3ffd9b96e40b8a
- efs-fuse:ded4b35f8e356a60bc7c3085ecc26f5f3bd3674a5268b47792f979f661a23824
- efs-mgmt:14b22af11c446a4a68069158cd550cbcb10357250a044b7fc9d9d6577c8f6aa7

Reproduce with existing SSH aliases/efs user, GCC/make/FUSE3/verbs prerequisites:
export exact08f source with git archive into a fresh owned evidence buildroot;
run the committed integration controller/gates linked above. Stage hash-verified
normal binaries on efs1, populate LOCAL/build.json with source/hashes and
fault_scope='none; normal binaries', then from the repository:
```
python3 scripts/soak/prepare_continuous.py LOCAL FRESH_IDENTITY /data1/efs/evidence/devel-soak-build-20261122
python3 scripts/soak/start_continuous.py LOCAL
```
Never rerun a launched identity. Exact manifests are in run.json/prepared.json;
startup.json RUNNING. At start+28.85s all10units active,4mounts present,
both groups voters0x7, fresh monitor allow_write=true, both leases granted.
efs1:23PASS/23cleaned;efs2:20PASS/20cleaned; no workload failures at that check.
Second observation at start+112.96s: efs1 88PASS/88cleaned and efs2 84PASS/84cleaned, proving progress; no workload failures. Coverage running; no completed coverage-round verdict yet. Early verification
before scheduled start found coverage-state absent, expected before its launch window.

Guards unchanged: Macfree100GiB, guestdata5GiB, guestOS1GiB,
MemAvailable200MiB,store6GiB,lease90s;node512M,client/workload/coverage250M.
Bounded monitor snapshots/logs and periodic review remain enabled. The initial
verification receipt and compact build/test logs remain outside Git under LOCAL
and /Users/mike/Documents/Codex/artifacts/four-timeouts-20261122/latest-devel-candidate.
Build/staging bulk PRUNED after owned-unit and process/cwd/exe/fd/mount closure checks. efs1 staging binaries removed with local staging-efs1-pruned.json receipt. efs3 source archive, build/object trees and staged binaries removed; compact controllers/logs/results/manifests/guards and SHA256SUMS retained. efs3 PRUNED.json SHA256:1bca1db0b72d7aeb0a98adcfa364bd55a2b0c7d99d611ac095674a6011cf6342. Active fixture untouched.

Prior Nov21 run first24h outcome remains COMPLETED_WITH_FAILURES_NOT_PASS,
then interrupted by VM shutdown. Independent post-reboot inspection found no
owned units/mounts/processes, but both workload status files were empty: no normal
terminal receipt or pruning claim. Preserve its compact evidence separately.
The original four recurring timeouts, intermittent flock EAGAIN and fsync EIO
remain OPEN; starting a repaired build does not establish their resolution.
For current-run shutdown use closure_gate.py then close_continuous.py;
prune only after verified owned closure. No snapshots or disk enlargement.

Documentation validation: initial derived-doc staleness and missing build-controller docs reference corrected; regenerated architecture documents and full make docs-check PASS. No product change during evidence publication.
