# K531: what would let a full stream drain (for 1.2; by reading, nothing built or run)

The starting point is [the loss tries' page](k531-loss-tries-20261224.md). Its reading that the head of the full stream
is the chunk's old recorded image was inferred there and has since been seen in one stuck round (its last section): stored, referenced, not done. Rules named below: [K225](../k/K225.md) (a ticket's verdict stays
readable until the chunk that waits for it has read it), [K237](../k/K237.md) (the chunks of one multi-chunk `write()`
publish together), K14 (a staged multi-chunk publication may still publish its objects).

## Does the bound alone close it?

The bound (`claude/k531-bound-devel`): while more than half of a chunk's stream is live, a full image is dropped only if
a newer one is **stored**, and spans are not used. By reading, **yes for the inferred cause**, both the `fsync()` that
cannot succeed and the stopped uploads: a later recorded image makes the old head unreferenced, the settle retires it
and the overtaken ones behind it. A writer that stops at any moment leaves at most about half a stream plus the uploads
in flight, so the next flush gets a ticket, is recorded and frees the head. **No for other heads:** a ticket held for a
verdict (K225), one under a staged publication (K14), or an upload that never returns still pins its stream, and the
bound does nothing for them. Measured so far: stuck in 0 of 14 rounds beside 4 of 14 on devel
([K531](../k/K531.md)); not proof.

## The four forms

| form | what it touches | without the bound's four times more fragments? |
|---|---|---|
| **a. Keep places back for a flush** (background uploads stop short of 4,096) | Neither rule. The flush's image is recorded (K171 rule B), its REPORT publishes, the old head is unreferenced and settled. Needs one place per upload a flush has in flight in that stream, not literally one; a stream is shared by chunks `ci`, `ci`+64, and by other files. Does not help a K14 or K225 head | Yes for `fsync()`/`close()`. It does nothing for background uploads, which still stop at the reduced limit while the writer runs |
| **b. A flush first publishes the last recorded image** | **K237:** the chunk is dirty, so its unit is held; publishing one chunk's old image with the others' newer ones is a `write()` seen half. It would need all chunks' images of one `write()`, which the client does not keep. Also publishes an older image after another mount may have written ([K236](../k/K236.md)) | Yes, but not allowed as described |
| **c. REPORT the head once the stream passes a fill** | The same as b, in the background: the unit holds the record back, so there is nothing to carry. A trigger of this kind was built and measured: stuck 2 of 10 beside devel's 2 of 10 (K531, wave 1924), and earlier 2 of 4 beside 0 of 4 (wave 1916); in wave 1924 every REPORT came back in 10 ms with rc 0 and the oldest ticket stayed | Yes, and it does not work while the unit is held |
| **d. Give `done` tickets back out of order** | The server retires only the head and keeps one floor per stream: a ticket at or below the floor reads `RETIRED`, which K225 takes as no verdict (`EIO`). So the floor must not move past a waiting head. It would take rejected tickets that stay as rows but no longer count against 4,096, and their fragments moved to the orphan list at rejection. K225's verdict stays readable; K14's busy answer stays per ticket | Yes. But the rows behind a stuck head are then unbounded, which is what the limit is for |

**Smallest of a and b: a.** It breaks no rule and is a client count. It is not enough alone: it saves `fsync()` and
`close()`, not the background uploads, and no form here helps a head held for a verdict or under a stage.
