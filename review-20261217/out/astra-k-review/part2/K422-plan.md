# K422 · Leave the zero half of a new fragment unallocated

**Rank 3 · 40 to 200 production lines · No format change**

## Test first

Extend `tests/test_store_overwrite.c` with a fresh, checksummed, all-zero fragment. Count bytes actually submitted and record logical size, allocated blocks and readback after a barrier and reopen. Today the payload and record are both written. Require only a record write on the new sparse path. Repeat over an existing nonzero fragment and check every previously nonzero byte. Include one nonzero byte at the very end as a control.

## Change

1. In `src/server/store.c:3611-3712`, identify ordinary data PUTs with a zero payload. Verify the bytes, including the zero-padding rule. A digest alone cannot authorize skipping data.
2. Require successful exclusive creation. The first-write hint currently permits plain creation. Route qualifying hinted writes through the existing exclusive path and handle an existing name with the full overwrite path.
3. In `shard_io_thread` at lines 2909–3062, issue a checked aligned write of the unchanged record page at the padded payload offset. Pass the full logical length to `finish_fragment_put`. Preserve failure cleanup and reject incomplete writes.

## What must stay true

Keep three fragments, placement, logical quota, direct I/O, checksum verification, durability barriers and repair behavior. A hole must read as zero. Test replay, ENOSPC and interrupted writes.

## Check the gain

Compare files just above the packing threshold, 32 KiB, 64 KiB and a control with both halves populated. Report device bytes, allocated blocks, CPU and write latency on the target filesystem. The file count and logical lengths stay unchanged. Require a physical saving without penalizing ordinary data.
