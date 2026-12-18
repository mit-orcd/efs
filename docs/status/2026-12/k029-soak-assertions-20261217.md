# K029 shared append qualification

Local regression PASS on 8131f8ca01398d6eb698b4be803b8c63bc480813. SK and SR NOTRUN.
Both invoke scripts/soak.py. The driver and each --io process now reject disabled
assertions before imports or work. The append writes once outside assert, checks
the record length, syncs and closes before returning its acknowledgment.

On 484e8f5fd359b1ed500ca6f698654c8da86572d4 the new regression exits 1 because
the optimized driver accepts --help. Separately the mocked -O child returned
writer 0 sequence 8 after sync and close without a write. Its empty readback
returned zero exit with missing=1. No historical soak result is inferred.

From the fixed checkout, ordinary Python with assertions enabled, no EFS binaries.
Tested on Darwin arm64, CPython 3.15.2. Reproduce the failing control in a
temporary source copy and the corrected comparison as follows.

```sh
(
  d=$(mktemp -d) || exit 1
  git archive 484e8f5fd359b1ed500ca6f698654c8da86572d4 scripts tests | tar -x -C "$d"
  cp tests/soak_assertions.py "$d/tests/"
  python3 -B "$d/tests/soak_assertions.py"  # expect failure at -O --help
  rm -r "$d"
)
python3 -B scripts/tests_for.py harness
python3 -B tests/soak_assertions.py
python3 -B tests/test_soak_driver.py
```

23 focused cases passed, also included in the existing 30 s driver recipe.
Twelve refusals cover -O, -OO and PYTHONOPTIMIZE=1 and 2 for help, append and
readback. Normal help, five write/sync/close outcomes, empty readback and four
parent controls cover a good pair of views, either view missing the record and
an independently optimized child. The injected short write returns 4095 of 4096
bytes and is never replayed. Each test subprocess has a 10 s timeout. The
focused fixture uses memory only. The existing suite also uses disposable local
files and cleans them. No cluster, mount, quota, transport or storage mode applies.

Integration, Linux gates and actual candidate SK/SR remain with the coordinator.
No deadlines, product code or candidate verdicts changed.
