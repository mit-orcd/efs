# K576: a server that cannot take a metadata copy is sent it again without pause (Dec 26)

Known limit in 1.0.1, by reading at `99b14b1145ca`; the runs below are of a later development build. The row is not on this commit.

- **Title:** A member that cannot import a snapshot is sent the whole image again at once, back to back, for as long as it fails.
- **Cause:** The leader resends on every AE rejection (on_ae_rep, ni<=1) and the refusal does not say it is lasting; a failed import step marks the store dirty and asks for a resync. By source only, not run, on 99b14b1145ca.
- **Owners:** raft (send_snap, on_ae_rep), server/raft_host (host_snap_chunk). K515 is the related row (silent member).
- **Reproducer:** Unit tests/test_raft test_snapshot_refused_for_good/_passing; live 60 s cell, member 3's KV barrier failing: 1,548 chunk-0 sends, ~1.4 M rejects on the join before the repair (d8f027a72d16).
- **Invariant:** A member whose refusal is lasting gets heartbeats only, no image and no entries, until its replies stop saying so; a passing refusal still catches up without a restart.
- **Owed:** 1.0.1 limits line; a measured minute on 99b14b1145ca (it has no fault hook). On the join after repair: 2 sends, rejects at heartbeat pace.

What stops the minute on 99b14b1145ca: the cell needs EFS_FAULT_KV_WAL_FAIL_FILE to make a member fail, and no
source file there reads it. A full drive or a failed .part write would need another way in, not built.

## Image re-send traffic, for the 1.0.1 notes line

Run I trust: build d8f027a72d16 (the join before the repair, NOT 99b14b1145ca), fcstor012, three efsd on loopback.
60 s of creates, one member's KV barrier failing. **1,548 image starts (chunk-0 sends; every send was chunk 0),
5,825,161,545 bytes.** The bytes are summed from the n= field of the leader's `send_snap incl=.. off=.. n=..` debug
lines (EFS_RAFT_DBG), so they are payload handed to the transport, not wire bytes. Store size: not measured; the two
image files grew from about 3 MB to about 7-8 MB each over the run. Log: fcstor012
/data1/01/k432t/k545f/rs-d8f027a72d16.snap.log.
The earlier 1,421 sends / 5,291,195,265 bytes is the same cell on build 03ae96377919, fcstor005,
/data1/01/k432m/reds/rb/t3.snap.log (same way of counting). Both are lowered memtable/L0 limits, one host.
