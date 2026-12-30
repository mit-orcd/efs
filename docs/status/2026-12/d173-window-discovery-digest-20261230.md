# D173 | Client admission, orphan discovery and live replica checks

Follow-up to the [three-member run](d173-three-host-10m-20261230.md).
Metadata only, TCP, no mount. Keep the same three-voter database in place.
An OPID row can now remember 32 replies. Use matched protocol 32 clients and
members. Once a writable store records the wider reader requirement, keep it
on a build that understands it.

## Live comparison method

Run `scripts/evidence/d173-batch/live.py` from the client binary directory
with a fresh name range. Its [instructions](../../../scripts/evidence/d173-batch/README.md)
include the arguments. Group 0 has its leader on voter 1. Place the group 2
leader on voter 1 or 3. Check group 0 on voter 1 and group 2 on voter 3
while one client adds 16,000 files in 16 new directories. Require both
leaders to commit during the checks and the writer to finish within them.
Read back every name. With the members still live, compare all three applied
positions, counts and per-kind digests for each group. Sample all members
throughout. Require the same terms and leaders, three voters, and a recent
acknowledgment from at least one other voter per leader.

The full check captures the applied and commit positions with a private view
of mutable rows and pins immutable segments. It releases the host mutex
before the scan. A full check may refuse a busy or oversized image and
only one may run per member. The 64 MiB capture budget limits accounted
memory. The time to copy the mutable rows can vary. Position-only checks
still use the short probe timeout.

The status parser tests are in `scripts/evidence/d173-batch/test_live.py`.
Require formation at the start and end. Record intermediate zero values.
In `host_formation_complete` a local cursor ahead of its durable position
can clear this flag during writes. Check for halted replicas, resync,
role and term changes, voter changes and stale acknowledgments on every poll.
