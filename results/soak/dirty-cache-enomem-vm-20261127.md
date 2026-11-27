# Dirty-cache ENOMEM fix and isolated VM rerun — 2026-11-27

**Dirty-cache workload PASS; overall launcher FAIL at store cleanup.** The original soak remains stopped; no remote activation.
This is a test of the failed isolated VM workload, not proof of the original
soak's root cause or closure of all K170 findings.

## Change and source

Private branch `codex/launcher-local-qualification`, tested source
`e136a4233679485575e24f06e7eb54514872ce13`.
Import the existing K170 drain-budget changes from `b707c1bf5` through
`2efeda7c4`, and replay changes `1ce21185a`, `296df9ba1`. Local product
commit `f9d05c458`; probe/fixture follow-ups `85f9cc58f`, `e136a4233`.

The buffer pool reports budget refusal separately from a real malloc failure.
Pressure flush and replay workers carry that allocation scope. Flush copies
leave room for parity buffers. A partially completed flush submits REPORT for
completed chunks; the writer waits for returned space within its existing
deadline. Actual allocation and storage failures retain their errors. The
probe checks the exact new owner body and preserves its return-value ordering.
No workload, deadline, cgroup limit or integrated launcher contract was relaxed.

## Method

Use the disposable Mac-hosted Tart VM `efs-launcher-qual-20261126` and the
[existing root-parent reproduction procedure](enomem-launcher-vm-20261127.md#reproduction).
Fedora 42 aarch64, kernel 6.19.14-108.fc42.aarch64, 4 vCPU, 4 GiB RAM,
12 GB CoW boot disk, no soak disk. Root controls inventory and systemd;
UID 1000 builds/runs three servers and two FUSE clients over loopback TCP.
Normal buffered POSIX I/O; 4 workers × 64 operations, followed by the original
300 MiB write/truncate/O_TRUNC case, fixed 240-second workload deadline.
Aggregate limits: 3 GiB RAM, 200% CPU, no swap; server children 512 MiB each,
client children 250 MiB each, stores 2 GiB logical quota per node, total
allocated fixture limit 6 GiB. Root observer: 512 MiB and 100% CPU.

The run uses `qualify_campaign.py ROOT 1000 normal` under the documented root
systemd envelope. All 415 exported files were compared with the tested Git
commit. Fresh nonce `0822077553d3a1741b47b2b9bd34b7ee`. Earlier failed stores
remain retained for the open investigation.

## Validation and limitations

23 affected client test scripts PASS, including both K170 tests, PUT/replay
workers, pressure admission and REPORT error handling. The initial cohort
fixture compile failure (missing NOMEM constant) was corrected and that test
rerun successfully. All 96 launcher tests PASS. Diagnostic probe: 28 actual-owner
cases, concurrent record and incomplete-capture controls PASS. Mutation tests:
37 drain and 27 replay mutants rejected, zero survivors. The drain fixture also
checks the pre-fix partial-flush behavior returns ENOMEM, whereas the fixed
path succeeds. Genuine malloc failures still return ENOMEM.

Commands: `python3 tests/test_k170_drain_scratch.py`,
`python3 tests/test_k170_replay_refusal.py`, the changed `tests/test_*.py`
and pressure tests, `python3 scripts/evidence/k170/drain_scratch_mutants.py`,
`python3 scripts/evidence/k170/replay_delta_mutants.py`, and
`python3 -m unittest discover -s scripts/evidence/enomem-admission -p 'test_*.py'`.

A first VM attempt, nonce `25f0eb81be921cadf83ab13f4b1dc3cb`, stopped before
build with `pressure owner changed`; the probe still expected the old source.
The matching upstream probe changes were imported, and its fixture corrected
to retain a body when no PUT succeeded. This failure is retained, not counted
as a workload run.

Raw evidence is outside Git under
`/Users/mike/Documents/Codex/2026-11-23/efs-enomem-integration/work/`:
`dirty-cache-*-20261127.txt`, source verification JSON, and
`launcher-full-0822077553d3a1741b47b2b9bd34b7ee.{json,log,tar}`.
The source metadata contains every exported file hash. No raw stores or logs
are committed. Parent chat `01a119fd-fc63-7fc3-9203-6c2a698b3f05` remains
unavailable; the attempted update returned “No Codex thread found.”

Canonical graph rebuild and 13 graph tests PASS (87.706 s). Coverage gaps remain:
partial protocol.h parsing, 91 symbol-less files, 3130 unresolved calls, and
4/24 owner paraphrases within ten nodes. Generated graph outputs were verified
and excluded from this private patch for regeneration during integration.

## VM results

The workload PASS: all 256 operations and `truncate_big_o_trunc_honest`,
including its initial 300 MiB write, passed. The truncate case took 19.9 seconds.
Client 1's joined capture has 995 requests and 995 completions, zero ENOMEM,
zero other admission errors and zero dropped records. Client 2 has a complete
joined capture with zero requests. Build, normal unmount, stopped descendants,
root-global process/mount/reference checks and reserved-port release PASS.
Parent elapsed 242.863 seconds; parent CPU 31.702 seconds. No workload retry
was performed after this passing run.

Compared with the previous source `4ec278de5`, which returned ENOMEM from
flush during the initial write, this workload now completes with identical
workload size, deadlines and memory limits. This is one isolated VM run,
not a new soak or proof of all concurrent K170 paths.

The overall launcher verdict remains FAIL: after outer retirement succeeded,
`cleanup_stores` rejected a store's `current` symlink with ELOOP. Its existing
openat2 NO_SYMLINKS policy correctly refused to traverse it. No policy was
weakened. The failed cleanup leaves the new owner tree partially sealed for
root review; payload pruning was not reported as successful. This is a separate
remaining launcher cleanup defect, not a write failure. The VM was shut down;
all prior failed stores and this sealed store remain retained for investigation.

Runtime InvocationID: `3209687f11eb461c8427a4cb895b27cf`.

Source archive SHA256: `3f0edc053b89c12c6e56ed635d8adc79bb37a210e2c7497be1af5cda7bfb6e41`.
Source digest: `9311c36a7bfbe913c184f56b67982495b13f55def319835b0c24c7c0b41c389a`.
Build digest: `41e9787480c729b324dc2aef02d5b20822df64d1b76d56796ac6b079d774f333`.

- efs-fuse: `ef197538b7093c4d8c66ab5d0f182abb6caf8071f8f40370d6d8062fda7b7ef1`

- efs-mgmt: `3cc67bb4d778eb9f03f27aef79bfca849f78bb140e61bed3705be8a2987cba10`

- efsd: `5687070f8145182db3d2b80e1e05a8fc7c10c117e23391e8dcde8ae039024c47`

Raw log archive: `/Users/mike/Documents/Codex/2026-11-23/efs-enomem-integration/work/dirty-cache-evidence-0822077553d3a1741b47b2b9bd34b7ee.tar`, SHA256 `0ebe8ab1b08428e430058d3b100068592db12e4cb6788be576bbafdf664e1773`.
Root result is beside the extracted archive in `outer-result.json`.

`make docs-check` PASS after updating catalogue counts, the flush concern map,
and generated architecture pages. Tart confirmed the isolated guest stopped.
The retained symlink is `stores/node1/mdraft/query-cache/current -> view-T3WPQS`
(with equivalent view links in nodes 2 and 3); none was followed or removed.
