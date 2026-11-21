# Deep-directory timeout recurs in normal09 round 10

**Verdict: OPEN / original 15-second latency gate FAIL in round 10.**
The LOOKUP parent-authority candidate is not a proven fix. Normal09 rounds 0–9
passed both deep cases; round 10 failed `dir_deep_nesting` with `timeout after
15s`, while `dir_deep_nesting_beyond_64` passed. All eleven saved round summaries
identify product `48300a2bca69ac3b18d40f0d149555e533787dc8`. This is recurrence
after ten successful rounds, not an estimate of independent failure probability
or evidence that the candidate caused the recurrence.

The round-10 full ordered suite completed with 215 PASS, 5 FAIL, 3 SKIP / 223.
The other failures were concurrent_creates_same_dir, dir_many_files,
mtime_monotonic_many_writes and names_crazy_dirs. Their presence does not prove
a shared cause. Parent owns the ongoing run and its final acceptance/pruning.

## Identity and evidence

Read-only local evidence directory:
`/Users/mike/Documents/Codex/efs-soak-continuous-qual-live-20261121-09`.
No raw run artifacts are copied into this repository.

- `coverage-round10-summary.json`, SHA-256
  `3e87da09c4ea848991e4b867d9ec78b0da1c559fb1e3313d23cdaba2874a5d8e`.
- `run.json`, SHA-256
  `a806d88b5ef9111c26dd0d839a25cb686204fdb85348af47b50ff0b224484451`.
- Product and harness source are both the exact `48300a2b...` revision above.
  Binary SHA-256: efsd `84aaba99b462b7b9863e3d005b7f9825fec9a41fa51dd6bf15af52de130e2221`;
  efs-fuse `23ec2ecae6505f748ae6b8b096e980446abaae8f919e3bb2f055b1c2729109ef`;
  efs-mgmt `e5c77a565e22f4cf48533bbbb475e2c1c93bece6d8ebe42b0561c9857a65836d`.
- Manifest identity `mac-continuous-qual-live-20261121-09`, continuous mode,
  hosts efs1/efs2/efs3, quota 2G; memory caps node512M/client250M/workload250M/
  coverage250M. Parent reports normal diagnostics-off execution with original
  full-suite deadlines/guards. The compact summary does not establish detailed
  hardware, transport or direct/buffered I/O configuration; use parent run
  evidence for those properties, not assumptions here.

## What the recurrence does and does not locate

The round-10 summary contains verdicts, not worker phase timestamps. The older
14.246104879-second creation interval came from a different diagnostic on
product52c5c54a6 and cannot identify the phase of this recurrence.

Source inspection at the deployed revision confirms that the base test uses
`os.makedirs` on a 60-component full path, writes/reads a leaf, recursively
removes the tree, and checks absence inside the timed body. The beyond-64 test
builds 99 ancestors via directory handles, then uses full paths for final
MKDIR/leaf/stat/readdir operations, without recursive removal inside its body.
Thus beyond-64 PASS does not isolate path depth, exclude cleanup cost, or prove
that growing-path creation is the current bottleneck. `invoke` also creates the
case directory before calling the body. These functions and `_deep_phase` are
identical between the isolated source and exact deployed source (AST-extracted
source segment equality checked locally).

## Bounded next attribution proposal — not launched

Use the existing phase-only collector only after the diagnostic switch has
human approval in the parent workflow. Automatic review previously rejected
that switch; this local work does not bypass it. No new campaign, observer,
VM operation, stop, redeploy or push is performed or requested by this note.

The first useful result is a phase record from a recurrence on the candidate:
worker entry/setup, create, leaf write/read, recursive cleanup, absence check
and completion. Keep the existing one-full-ordered-round scope, original case
budgets and bounded records; a passing diagnostic round is inconclusive and
does not authorize automatic repetition or longer deadlines. Do not replace
`os.makedirs` with a different traversal merely to instrument it.

Interpret only paired same-worker monotonic endpoints. If creation dominates
again, a subsequent separately reviewed plan can distinguish LOOKUP/MKDIR and
parent-authority/retry time. If cleanup dominates, investigate cleanup instead.
Missing endpoints or the last observed marker identify neither a stuck syscall
nor a complete duration. No additional product optimization is justified by
the current verdict-only evidence. Historical 11 invalid datagrams remain
unclassified; the corrected collector does not recover discarded payloads.

## Local validation

At isolated source `0db8965d39898f53ea3a8a86f972452f068afecd`, Darwin arm64,
Python3.15.2: read all eleven `coverage-roundN-summary.json` files, asserted the
exact source and the two expected verdicts (round0 uses `cases`; later summaries
use `deep_cases`): PASS. No mount, network, cluster fixture or cleanup required.
The following parser-only checks passed 4 tests, without socket activation:

```sh
python3 -m unittest discover -s tests -p test_soak_deep_phase_only.py -k parser
python3 -m unittest discover -s tests -p test_soak_deep_phase_only.py -k startup
python3 -m unittest discover -s tests -p test_soak_deep_phase_only.py -k other_case
```

No product or harness code changed. Earlier local/Linux regression passes remain
valid for their tested scope; they do not supersede this loaded latency failure.
See [candidate qualification](deep-lookup-parent-candidate-20261120.md) and
[earlier phase/design evidence](deep-lookup-parent-authority-design-20261120.md).
