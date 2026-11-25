# ENOMEM admission capture controls

Diagnostic preparation only. `discriminator.py` transforms a private source
copy and classifies bounded terminal records. `capture.h` binds a preopened
capture descriptor to independently supplied producer identity; `terminal.h`
records failure-only admission events without operation-path I/O.

Local checks:

```sh
python3 scripts/evidence/enomem-admission/test_discriminator.py
python3 scripts/evidence/enomem-admission/test_capture.py
```

These controls do not provide a launcher, resource containment, a qualified
Linux build, mounted capture, or natural ENOMEM reproduction. The caller must
prove worker join before capture completion. Unfinished launcher/backend work
remains separate and OPEN. No soak restart is authorized.

## Selectively integrated local contracts

`make test-enomem-contracts-local` validates nonexecuting plan/runtime contracts,
namespace alias projections, supplied retirement records and workload results.
`campaign_contract.py` only constructs argv and validates records; it does not
run them. `workload_result.py` reads bounded local results and starts no workers.
The runtime launcher, backend and privileged cleanup are deliberately absent.
The open launcher chat retains them pending Linux qualification.
See `results/soak/enomem-contract-review-20261124.md` for scope and review findings.
