# Row text changes from packages 1.0.8 to 1.0.11 (Dec 30, 2026)

For the tech lead; no K row was edited. Sources: [1.0.8](grok-108-closed-20261230.md),
[1.0.9](astra-109-closed-20261230.md), [1.0.10](grok-110-closed-20261230.md), [1.0.11](astra-111-closed-20261230.md).

| Row | Change |
|---|---|
| K604 | measured on node9900: the fix spreads fetches over all 62 workers, no gain overall (1.05 only with 16 readers over RDMA); not kept |
| K665 | no gain in exclusive runs; not kept |
| K667 | one in-order reader gains, 16 and 32 readers 15 % to 35 % slower; not kept |
| K607 | not reproduced as stated: one extra GETCHUNKS and 2 GETATTR beyond open, by count; ranges not seen |
| K322 | shared counter not visible in CPU samples (32 readers, TCP, one run); cache-line cost not measured |
| K676 | repaired on `astra/109`: `EFBIG` from `fallocate()` past the limit. Add why: the limit under `#ifdef FUSE_USE_VERSION` serves a test fixture |
| K439 | open: blocking rewrite `EIO`, shown in a unit only; needs `write.c` |
| K466 | diagnostics on `astra/109`, to be bounded at the join; cause shown only under an injected 80 ms fsync delay; two readbacks and one unclean exit open |
| K534 | test repair on `astra/109` |
| K530 | two incomplete test-only modes removed on `astra/109` |
| K435 | measured: seals are not collected after a clean restart; 10,000 sessions leave 560,000 bytes (40,960,000 allocated) per member |
| K380 | shown with a constructed journal loss: space only, names `ENOENT`. Repair after 1.0.4: ask a hosting member |
| K554 | open: `open()` of another file `EIO` after 30 s (unit, not run on a mount); the send takes 489.6 s of the unit's clock. Needs `release.c` |
| K277 | measured: mtime 1.484 ms against chmod 1.105 ms (TCP, 1 thread); same requests; the server was not timed |
| K669 | measured: about 3,300 creates/s from 16 writers on; two sends per create; their time share not measured |
| K315 | dropped, below 5 % of CPU samples; lock waiting not measured |
| K408 | five Linux waits monotonic on `astra/111`; other callers stay open |
| K213 | the whole-chunk test no longer fails on latency; the lost REPORT rounds stay open |
| K467 | open: `chown()` of a set-ID file can change the mode alone (unit) |
| K479 | narrower title: `fsync()` returns 0 with one good fragment when one slot is known missing and another was silently damaged afterwards. Stated limit, the scrub answers it; the second loss is not recorded; link K476 |
| K644 | dropped, below 5 % |
