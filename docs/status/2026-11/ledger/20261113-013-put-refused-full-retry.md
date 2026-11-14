# Refused full-chunk PUT stays retryable

- [Refused full-chunk PUT stays retryable](../put-refused-full-retry-20261113.md): **Nov 13 (Task HC): fix ported from w123 `4713bed36`, PASS unit and mutant**. In `dcache_flush_slot_inner_budgeted` (`write.c:7576`) a refused PUT of a full-chunk snapshot left the entry clean, so the bytes were never retried; `tests/test_put_window_callers.py fail` fails on devel `8a70eb7c8` and passes with the fix. The live driver did not reproduce it on devel (NOTRUN).
