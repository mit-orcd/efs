K1 — OPEN + CLEAR_PENDING took 97.8% of post-submit time with one writer. From 1 to 24 writers, CREATE grew by 11.596 ms, including 5.727 ms after submit.
K2 — Sync time per create was 10.299 ms on the group 0 leader and 9.100 ms on a follower of both groups. Submit-only time is NOTRUN because the summaries lack request boundaries.
K3 — One leader was 24.82% faster in K3 (T then S) and 26.92% faster in J3c (S then T).
Evidence — Both clusters stopped and both holds released. All output retained. Two unmatched startup sends preceded the measured calls. See paths.md.
