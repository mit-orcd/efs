# A11-CSUM options · 2026-12-18

Devel `dcf100f2bae407b5ced324d3b26ad3871d429155` · design only

## Page 1 · CPU work per GiB

Rankings depend on the workload and eligible hosts. The estimates use
median standalone nanoseconds per physical byte or per hash, multiplied
by the count of bytes or passes attributable to a GiB of application
I/O. They do not combine rates from different hosts in one comparison.
CPU-seconds sum the work of the client and the members. Concurrent work
can overlap. The live AVX2/SSE4.1 fixture confirms that hashing is
material in the sampled windows, but does not give an end-to-end saving.

| Rank and eligible workload | CPU-seconds saved per GiB written | CPU-seconds saved per GiB read |
| --- | ---: | ---: |
| **1. Compact an eligible small span** | **35.66** in the illustrated 4 KiB overwrite case | **Unranked.** Depends on overlay fetches and base reads. |
| **2. Select wide dispatch on capable hardware** | **1.44** across all roles, or **0.72** for the client alone | **0.96** across both roles, or **0.48** for the client alone |
| **3. Reuse an unchanged locally verified buffer's digest** | **0.42 × eligible pass GiB per logical GiB** | **0.42 × eligible pass GiB per logical GiB** |
| **4. Fuse receive verification with buffer handling** | **0 eliminated hashes**; any CPU gain from avoiding a copy is unmeasured | **0 eliminated hashes**; any CPU gain from avoiding a copy is unmeasured |

**1. Compact span example.** Assume one eligible nonzero 4 KiB overwrite
per flushed object, all three PUTs accepted, no retries, three client
hashes, and one receive hash per member. Today each pass covers 64 KiB.
Model the A11-G aligned compact payload as 4 KiB per fragment. The
fcstor005 AVX2/SSE4.1 medians were 25.803 and 3.132 µs per pass. Six
passes save about 136 µs per such overwrite. Apply the model only to
eligible flushes. Coalescing, folds, sparse zeros and reconstruction
change the number of physical bytes or passes. On reads, a compact
span can reduce verified bytes for a fetched overlay, while the base
may still require full-fragment reads. Measure the read amplification
before assigning a per-GiB rank.

**2. Wide dispatch example.** On nuc, the same-host difference was
0.446 ns/byte for a 64 KiB pass, SSE2 to AVX-512F/VL. A logical GiB
written with full 2+1 protection hashes 1.5 GiB on the client and
1.5 GiB across the destinations. A logical GiB read via two data
fragments hashes 1 GiB on the serving members and 1 GiB on the client.
These are SSE2-to-AVX-512 examples, not estimates for switching a
production AVX2 build or for hardware that lacks AVX-512.

**3. Local reuse example.** The fcstor005 AVX2/SSE4.1 64 KiB median
of 0.394 ns/byte gives about 0.42 CPU-seconds per GiB of eliminated
pass bytes. A local repair source or local packer may have two
checks over the same buffer. Ordinary remote read and write paths
contribute zero eligible bytes to this option. Establish the eligible
byte fraction before comparing it to either workload-wide option.

## Page 2 · Corruption coverage and proof obligations

| Option | Evidence required before changing a verifier | Format and wire |
| --- | --- | --- |
| Compact spans | Bind logical offset, visible length, padded fragment length, geometry, object identity and digest. Prove deterministic padding, exact reconstruct/overlay for every fragment pair, and equivalence across truncate, fold, retry, rebuild, DATA_PROVE and member return. Inject corruption around logical/physical boundaries and in padding, plus stale or mismatched descriptors. Continue hashing the full physical representation at intake, stored reads and client arrival. Hashing just the changed bytes of the current full image would leave existing physical bytes unchecked. | **Changes representation and wire semantics.** A11-G carries geometry and object kind through tickets, metadata, storage and reads. |
| Wide dispatch | Show equal digests across supported SIMD paths, alignment, lengths, padding and cache cases. Verify OS-enabled feature dispatch, effective per-process ISA and no unsupported instruction faults. Exercise the separately configured ASan build on xorinox, where the current gate uses x86-64-v3. All corruption windows remain covered by the same passes. | **No change.** |
| Same-buffer digest reuse | Limit reuse to one uninterrupted immutable buffer and exact length. Keep both comparisons when a local GET record and the repair mark or pack reference are distinct authorities. Prove buffer ownership through the final consumer and refuse stale identity, wrong expected digests, and post-validation mutation. A separate readback, boot or network hop makes the saved digest inapplicable. | **No change** for local reuse. |
| One receiver pass for multiple checks | For two expected digests over the exact same final buffer, compute once and compare to both. Ordinary and packed receives already do this where both reference digests are available. Any copy-fusion must validate the bytes actually handed to the consumer; inject corruption after the server hash, at receive, and in the final buffer. Member GET still catches a damaged copy before root selection and client receive still catches corruption after send. One hash across both hosts cannot cover both windows. | **No change** for local calculation or copy-fusion. Removing an endpoint check would weaken verification. |

Proof context and measured inputs are in the [A11-CSUM evidence report](a11-csum-20261218.md).
No option assumes new defaults, acceptance bounds, or a product change.
