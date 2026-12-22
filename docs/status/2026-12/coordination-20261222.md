# Coordination notes, Dec 22 2026 (tech lead)

## Host-hold breach on fcstor003

- What: hunt-k427's first confirming arm (Xrdma1, K427) ran one RDMA client mount and its sampler load on fcstor003 after the tracker refused the hold; its command chain did not stop on the refused checkout.
- When (UTC, from its logs): mount from 15:43:30.4Z to 15:43:50.96Z, about 20 s; its members ran on node9900 (held), 15:43:23.3Z to 15:44:06.8Z.
- Whose hold was disturbed: fcstor003 was held for the tech lead's own K444 compare (activity cluster, title 'K005 fence cell', alternated make -i test devel against the K444 branch). Timings from that window are not usable; the compare's pass and fail lists stand only if both arms are equal outside it, else the affected arm is rerun (told to test-k293).
- Result discarded: Xrdma1 is not evidence; the confirming run was repeated on fcstor006 under a granted hold (Xrdma3, [K427](../k/K427.md)).
- Rule restated to the worker: every run chain starts `.claude/coord-scripts/checkout.sh ... && run`; a refused hold stops the chain.

## Pushed

- devel pushed to origin on the user's yes: c089a79b6..7e7cbf3dd (fast-forward, 217 commits), after the A14 raft bench brief (a5247cf56) and the standing_cluster.sh driver merge (7e7cbf3dd).
