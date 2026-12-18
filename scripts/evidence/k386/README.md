# Ordered K122 evidence

Run [ordered.py](ordered.py) independently for [K213 whole](../../../docs/status/k/K213.md)
and [K386 multi8](../../../docs/status/k/K386.md). Use the complete launch
history for that mode through the review cutoff. Never extract three
successes from a sorted summary.

```sh
python3 -B scripts/evidence/k386/ordered.py "$ledger" --mode whole \
  --source "$revision" --build "$build_id" --host "$physical_host" \
  --first "$first" --last "$last" --sha256 "$trusted_digest"
```

For multi8 use its own ledger, digest and inclusive sequence bounds with
`--mode multi8`. The coordinator must independently supply the full source
commit, immutable build identity, physical host, positive first and last
launch numbers and SHA-256 of the exact ledger bytes. The launch authority
must bind each unique run ID to an actual invocation and complete transcript,
including failed and skipped attempts. A digest computed from submitted
results alone cannot establish that trust. Without authoritative records
withhold credit. Relabelled identical logs cannot be distinguished from
independent identical output by this tool.

Input is a JSON object with `unfiltered: true` and an `attempts` array in
launch order. Each entry contains integer `seq`, string `run_id`, `source`,
`build`, `host`, `command`, integer process exit `rc`, `complete_log: true`
and `output` with verbatim child output. Use the exact catalogue command
`python3 tests/test_k122_same_chunk.py` (optional explicit whole) or
append ` multi8`. See [inert fixtures](test_ordered.py).

Exit 2 rejects malformed or untrusted history. Exit 1 withholds when any
of the final three attempts lacks a clean exit and exact four-line PASS.
Exit 0 means only the final three meet the evidence predicate. The JSON
retains earlier failures. Extra output cannot earn credit. The rounded
maximum includes close and may exceed the write maximum. Trust the
driver's unrounded decision, never the displayed duration alone.

## Offline evidence

PASS at dfb4c8b2f14372be6ba930769a392ba2cdf52983 based on
164e82ee9f16118315dde659b02fdcb7b23ae99d. Darwin arm64, Python 3.15.2
standard library. Run from repository root.

```sh
python3 -B scripts/evidence/k386/test_ordered.py -v
python3 -B tests/test_k386_writer_verdict.py
```

Four history groups and seven driver groups passed. The mocked driver
simulates four writers with 250 whole or 60 multi8 calls each. Closing at
1 or 8 seconds passes, 0.0004 seconds later fails despite equal rounding.
For each mode a success-only filter counted three in PFPP. Ordered CLI
checks returned 1 for PFPP and 0 for PPP and FPPP, retaining the failure.
All six digests invalidated by appending one space returned 2.

These are synthetic histories. No hosts, native binaries, storage, quota,
mounts, network, cleanup or candidate qualification. Real launch provenance,
actual latency and both candidate triples remain outstanding.
