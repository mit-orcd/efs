L1 — One mount leveled off by 24 writers at about 1,840 creates/s with one leader, compared with J2’s 1,120 at 12 writers with separate leaders.
L2 — All 10,000 one-writer files kept K1’s six exchanges. Four median waits were near 3 ms. The two queries took 0.097 and 5.312 ms.
L3 — One leader was 47.77% faster than two on devel (4,074 vs 2,757 creates/s).
Evidence — Both clusters stopped and both holds released. All output retained. Two unmatched startup sends preceded the measured calls. See paths.md.
