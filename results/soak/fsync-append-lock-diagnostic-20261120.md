# Failure-only append-lock attribution

Gate: run08 final fsync EIO investigation. Diagnostic regression PASS;
natural cause remains OPEN. This implements the next-attribution proposal in
[the characterization evidence](fsync-append-lock-attribution-20261120.md),
not a product fix or a natural failure reproduction.

Base: `9c0bbcc9a` (coordinator-integrated characterization).
Tested code: `ff67328c3a05b00554b87aea52ee9fc57b93bcab`.
Branch: `codex/fsync-lock-attribution-20261120`.
No live fixture, deadline, memory budget, deployment or production binary
changed in this chat. Linux build/live attribution NOTRUN here.

## Changes and semantics

The existing prefix `flush-prepare-fail ino=... stage=append-lock rc=...`
is unchanged. Only that failed lock return appends:

- `start_ms`: monotonic time used to establish the flush wrapper's budget.
- `wb_return_ms`: successful writeback return, before append-mutex lookup.
- `lock_entry_ms`, `lock_return_ms`: immediately around the budgeted lock path.
- `inherited_deadline_ms`: caller deadline before the wrapper, including zero.
- `effective_deadline_ms`: min(nonzero inherited, start+30000).
- `stripe`: the actual 64-stripe inode mapping.
- `deadline_before_attempt`: one only when BUSY occurred without any mutex call.

`wb_lock_budget_observed` contains the same deadline checks, blocking/no-deadline
branch, trylock order, 1 ms sleeps and error mapping. Its optional output records
whether a mutex call ran. The existing `wb_lock_budget` delegates with NULL;
only this flush diagnostic requests the observation. There is no extra deadline
check that could change the decision or guess the first-attempt flag from the
entry timestamp. Flush restores the caller's deadline exactly as before.
No success logging was added; opt-in existing CLOSE-PROF is retained. EIO
mapping and ownership/refusal behavior are unchanged. Instrumentation adds
monotonic timestamp reads, so it is not a claim of zero execution overhead.

The compact fixture archive did not select `flush-prepare-fail` previously.
Its bounded key list now includes the existing prefix. Maximum-width integer
fields fit its unchanged 600-character limit and 64-line ring. This changes
future archive collection only, not an active fixture.

## Deterministic controls and reproduction

Local Darwin arm64, Apple clang21.0.0 (clang-2100.3.34.2), Python3.15.2.
Temporary C binaries compile with `-std=gnu11 -Wall -Wextra -Werror -pthread`.
No network, mount, daemon, transport, buffered/direct I/O or quota fixture.
Production lock mapping/helper and flush path run with real pthread holder
synchronization; time, writeback and storage completion are adapters.

```sh
python3 tests/test_append_lock_attribution.py
EXTRA_CFLAGS='-fsanitize=address,undefined -fno-omit-frame-pointer' python3 tests/test_append_lock_attribution.py
python3 tests/test_append_flush_budget.py
python3 tests/test_wb_drain_budget.py
python3 tests/test_pressure_contention.py
python3 tests/test_append_reserve_budget.py
python3 tests/test_write_budget.py
python3 tests/test_soak_fixture_archive.py
```

All seven scripts PASS, including seven archive cases; attribution also PASS
under ASan/UBSan. Temporary compiled files auto-clean. No raw logs or payloads
are committed. Source bytes were tested and then committed unchanged.

For inode41755, stripe12, inherited deadline110, start100:

| Control | wb return / lock entry / return | First attempt prevented | Result |
| --- | --- | --- | --- |
| Free stripe, budget consumed by writeback adapter | 110 / 110 / 110 | 1 | BUSY; zero PUT/REPORT |
| Inode41829 holds same stripe | 100 / 100 / 110 | 0 | BUSY; ten sleeps, zero PUT/REPORT |
| Inode41756 holds stripe45 | no failure line | not emitted | OK; one PUT/REPORT |
| Expiration inside first lock deadline check | 100 / 100 / 110 | 1 | BUSY; zero sleeps/PUT/REPORT |

A no-parent control records inherited=0/effective=30100 and restores zero.
Tests assert exact fields, unchanged return codes and counters, mutex cleanup,
parent-deadline restoration and silence on success. The check-time expiration
case prevents substituting a pre-call clock comparison for the actual branch.
Existing flush/drain/reservation regressions validate the shared helper callers.
The archive test confirms complete diagnostic retention after simulated pruning.

## Limits and coordinator handoff

Self-review checked unchanged decision order and errno/ownership behavior, no
success log path, thread-local observations (stack output, no shared trace state),
accurate inherited/effective distinction, and collector bounds. The additional
fields do not identify a holder or distinguish same-inode holding from an
unrelated colliding owner or repeated reacquisition. A BUSY line with
`deadline_before_attempt=0` means a mutex call was attempted, not proof of a
leaked lock or starvation. Coordinator owns exact Linux build/review and any
future deployment. No claim is made that the run08 natural cause is reproduced.
