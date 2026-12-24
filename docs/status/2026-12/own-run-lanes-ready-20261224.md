# `test_own_run_lanes`: "both lanes must become ready" (Dec 24)

Verdict: the test's own defect, fixed. No lane hung and the runner is not slow.

The two lanes' stubs share one pipe. With `PYTHONUNBUFFERED=1` a `print()` sends
the word, the number and the newline in separate writes, so the two lines can mix
and neither starts with `READY `. The test then waits 2 s for more and fails.
`make -i test` run without that variable passes by this.

One red run, devel `852ea799f0`, `fstor007`, load `4.91 6.38 7.42`:

```
RED after 2.0 got b'READYREADY  137093137089\n\n'
both lanes' run_cmds.sh stubs alive, state S, wait_for_partner, 2 s old
all 10 files planned; nothing more within 30 s
```

Repair: the stub writes its line with one `os.write()`. The 2 s stay.

`fstor007`, `python3 tests/test_own_run_lanes.py` alone, 20 runs each:

| Tree | `PYTHONUNBUFFERED` | Failed |
|---|---|---|
| devel `852ea799f0` | unset | 0 |
| devel `852ea799f0` | `1` | 19 |
| with the repair | `1` | 0 |
| with the repair | empty | 0 |

The repaired test file was run inside the devel tree; the branch changes no other
file the test uses. Earlier counts reported from K520 and K480 runs ("devel 4 of
6") had `PYTHONUNBUFFERED=1` set by the run script.
