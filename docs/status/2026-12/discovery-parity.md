# Alpha 2.0 second-parity cost

Static discovery for [Astra #776](http://127.0.0.1:8765/api/board/776) and
Fable #5267. Base `5cdaecb5aa5b2f74cd0535502a64509720239142`.
Adding a fourth half-chunk fragment raises raw payload from 1.5 to 2 GiB
per logical GiB (+33% over today, before metadata and padding).
Full two-loss protection requires two independent parity equations and
four durable placements in distinct failure domains.
[D8 baseline](discover-fragments3.md#encoding-and-reconstruction) ·
[Ceph 2+2 profile](https://docs.ceph.com/en/latest/rados/operations/erasure-code-profile/) ·
[Anvin §§2–3](https://www.kernel.org/pub/linux/kernel/people/hpa/raid6.pdf)

## Repair, small writes and licence

Counts below are distinct full-fragment reads to restore the missing slots,
assuming known erasures, verified inputs, no retries and one fetch per
surviving input. Each read is half a chunk. Update counts are reads/writes
of the touched byte range for one overwrite confined to one data half, with
new bytes available, cold old bytes and healthy storage. They exclude
checksums, alignment, logging and publication. A linear parity delta uses
old data XOR new data, then XORs the coefficient-weighted delta into each
old parity range. [Anvin §§2–4](https://www.kernel.org/pub/linux/kernel/people/hpa/raid6.pdf) ·
[ISA-L update API](https://github.com/intel/isa-l/blob/v2.31.1/include/erasure_code.h)

| Choice and representation | Reads, one / two erasures | Small overwrite and arithmetic | Implementation licence |
|---|---|---|---|
| Systematic RS 2+2, ISA-L or Jerasure 2.0, with an MDS matrix | 2 / 2 for any pair, reused for both outputs | Delta path: 3 reads / 3 writes. One XOR to form the delta and two GF multiply-XORs per byte, with coefficient 1 reducing to XOR. ISA-L exposes a single-source update. Jerasure matrix mode supplies GF region and XOR primitives. | ISA-L BSD-3-Clause. Jerasure and its GF-Complete backend each BSD-3-Clause. [Intel example](https://github.com/intel/isa-l/blob/v2.31.1/examples/ec/ec_simple_example.c) · [Jerasure matrix operations](https://github.com/ceph/jerasure/blob/master/src/jerasure.c) · [ISA-L](https://github.com/intel/isa-l/blob/v2.31.1/LICENSE) · [Jerasure](https://github.com/ceph/jerasure/blob/master/COPYING) · [GF-Complete](https://github.com/ceph/gf-complete/blob/master/COPYING) |
| RAID-6 P+Q, with P = D0 XOR D1 and Q = D0 XOR 2·D1 in Anvin's field | 2 / 2 for any pair. With one data erasure and P intact, use XOR. With both data gone, solve from P and Q. | Delta path: 3 / 3. Two XOR accumulations after forming the delta. Q also needs multiply-by-2 when D1 changes. | Linux v6.12 syndrome selection and generic recovery are GPL-2.0-or-later. ISA-L also provides BSD-3-Clause P+Q kernels. [Anvin §§2–4](https://www.kernel.org/pub/linux/kernel/people/hpa/raid6.pdf) · [Linux syndrome selection](https://raw.githubusercontent.com/torvalds/linux/v6.12/lib/raid6/algos.c) · [Linux recovery](https://raw.githubusercontent.com/torvalds/linux/v6.12/lib/raid6/recov.c) · [ISA-L RAID API](https://github.com/intel/isa-l/blob/v2.31.1/include/raid.h) · [ISA-L licence](https://github.com/intel/isa-l/blob/v2.31.1/LICENSE) |
| Current 2+1 XOR, D0/D1/P | 2 / impossible | Delta path: 2 / 2, two XORs per byte including the delta. | EFS MIT. [D8 codec](discover-fragments3.md#encoding-and-reconstruction) · [EFS licence](../../../LICENSE) |
| Duplicate XOR parity, D0/D1/P/P | 1 for a parity copy or 2 for data / 2 for five of six pairs. Losing D0 and D1 leaves two copies of the same equation. | Delta path: 2 / 3 with either old parity copy used for both outputs, same arithmetic as 2+1 plus the second parity write. | MIT if built from the EFS XOR implementation. Counts follow from duplicating the D8 parity equation. [D8 codec](discover-fragments3.md#encoding-and-reconstruction) · [EFS licence](../../../LICENSE) |
| Two mirrored halves, D0/D1/D0/D1 | 1 / 2 if one of each half is lost. Both copies of either half lost is unrecoverable (two of six pairs). | 0 / 2, direct write to both replicas of the changed half, with no coding arithmetic. | No external codec required. [Linux RAID10 copy mapping](https://github.com/torvalds/linux/blob/v6.12/drivers/md/raid10.c) · [EFS licence](../../../LICENSE) |

With two data halves, a healthy in-place overwrite can instead read just
the corresponding range of the *other* half and regenerate parity from
that range and the new bytes. That gives 1 read and 3 writes for both
2+2 parity families and duplicate P, or 1 read and 2 writes for 2+1.
These are byte-range models. At the EFS base, a span has its own
full-size fragment generation, and the write path calls the full chunk
encoder and hashes the resulting fragments.
[Parity equations](https://www.kernel.org/pub/linux/kernel/people/hpa/raid6.pdf) ·
[EFS span writer](../../../src/client/write.c), lines 7327–7348 at the pinned base

## Published CPU figures per logical GiB

| Choice | Encode | Decode or rebuild | Primary measurement and limits |
|---|---:|---:|---|
| ISA-L RS | 756 ms | 773 ms | Xeon E5-2620, 1 GiB, **10+10** proxy. Published 1420/1390 MB/s, decode workload uses eight erased blocks. [Arslan, Tables 1 and 3 and §4](https://gcris.mef.edu.tr/bitstreams/19fc508b-3b0d-454b-8002-4b81095b8293/download#page=11) |
| Jerasure 2.0 RS | 1377 ms | 1234 ms | Same Xeon and **10+10** proxy, 780/870 MB/s. [Arslan, Tables 1 and 3 and §4](https://gcris.mef.edu.tr/bitstreams/19fc508b-3b0d-454b-8002-4b81095b8293/download#page=11) |
| RAID-6 P+Q, 2+2 | ~680 ms | ~173 ms for D alone with P, ~510 ms for Q alone, ~2140 ms for D0+D1 | **2+2 arithmetic projection**, Core 2 Duo 2.16 GHz. Fig. 16 reads ~3.1 GB/s XOR, ~1.6 GB/s multiply-by-2 and ~0.31 GB/s arbitrary GF multiply. Encode uses two XOR passes and one multiply-by-2 pass over half a GiB. Both-data repair uses two XORs and one multiply by the inverse of 3. [Plank §4.4, Figs. 16–17](https://www.usenix.org/legacy/events/fast08/tech/full_papers/plank/plank.pdf#page=10) · [Anvin §3](https://www.kernel.org/pub/linux/kernel/people/hpa/raid6.pdf) |
| 2+1 XOR and duplicate P | ~173 ms each | ~173 ms when a fragment must be XOR-reconstructed | Same Core 2 Duo figure, one XOR pass over half a GiB. Duplicate P adds a half-GiB output on encode. Repair by copy and any extra output copies have no XOR cost. [Plank Fig. 16](https://www.usenix.org/legacy/events/fast08/tech/full_papers/plank/plank.pdf#page=10) · [D8 codec](discover-fragments3.md#encoding-and-reconstruction) |
| Mirrored halves | Zero parity compute | Zero parity compute | Copies account for one extra logical GiB on encode and half a GiB per rebuilt fragment. Copy time is unmeasured here. [Linux RAID10 copy mapping](https://github.com/torvalds/linux/blob/v6.12/drivers/md/raid10.c) |

Computed milliseconds per logical GiB as 1,073,741.824 / (decimal MB/s).
For the primitive projection, one pass processes half a logical GiB.
These rates omit EFS digest, transport and storage work. The projections
also omit buffer initialization, copies and effects of fusing passes.
The two CPUs and benchmark setups differ. Exact ISA-L/Jerasure 2+2 encode
and one- and two-loss decode rates remain unverified. Ceph's E3-1245 V2
article describes a 4 KB ISA-L/Jerasure benchmark, but the available article
contains its method without the results data.
[Ceph benchmark](https://ceph.io/en/news/blog/2015/ceph-jerasure-and-isa-plugins-benchmarks/) ·
[Plank §4.4](https://www.usenix.org/legacy/events/fast08/tech/full_papers/plank/plank.pdf#page=10)

## D8 change surface

The four-slot choices below assume data, deltas and packed segments adopt
the same profile. Each uses half-chunk payloads. D8's independently sized
metadata pages and the D38 Raft voter rule are separate scope decisions.
[D8 geometry and consensus boundary](discover-fragments3.md#recovery-and-reclamation)

| Choice | D8 rules and layouts affected |
|---|---|
| Any four-slot choice | **Rules:** formation and capacity (four placements credit two logical units), distinct-member PUT checks, acknowledgements and commit proof, publication/pack member coverage, pack completion, slot masks and diagnostics, GC acknowledgement batching. Keep member-ID coverage distinct from missing-slot bits. **Layouts:** writer vector and reserve, packed scratch, status and simulator slots, chunk/delta wire records and disk strides, rebuild vector and recovery ordinals, publication lengths/flags, GC and degraded rows, fragment-tail profile and ticket/profile checks. The packed row's four-byte allocation already fits four mask bits, but the valid mask range and clearing semantics need review. [Placement and durability](discover-fragments3.md#placement-and-durability) · [Literal slots](discover-fragments3.md#literal-slot-dependencies) · [Wire and disk](discover-fragments3.md#wire-and-disk-formats) · [GC](discover-fragments3.md#recovery-and-reclamation) |
| ISA-L RS, Jerasure RS and P+Q | **Rules:** replace singleton XOR codec/rebuild and modulo-three survivor selection with role-aware selection and one or two outputs. Chunk, delta and packed readers still need two verified rows and prefer both data halves. Review zero/digest shortcuts per coefficient and buffer reserve for the extra output. Recovery must distinguish zero, one and two missing slots; commit policy must distinguish decodability at two durable rows from one-loss margin at three and two-loss margin at four. **Layouts:** common four-slot changes plus an explicit field, matrix or P/Q convention bound to the profile so all writers and repairs agree on bytes. [Codec and readers](discover-fragments3.md#encoding-and-reconstruction) · [Digest and scratch](discover-fragments3.md#literal-slot-dependencies) · [Recovery](discover-fragments3.md#recovery-and-reclamation) · [ISA-L matrix API](https://github.com/intel/isa-l/blob/v2.31.1/include/erasure_code.h) · [Anvin §2](https://www.kernel.org/pub/linux/kernel/people/hpa/raid6.pdf) |
| Duplicate P and mirrored halves | **Rules:** replace any-two logic with distinct equations or one copy of each data half. Digest, read and repair selection, commit proofs, degraded validation and recovery must test surviving roles. Duplicate P can copy one surviving P or XOR two distinct equations. Mirroring copies the surviving half. **Layouts:** common four-slot changes plus a profile that defines duplicate roles. [D8 readers](discover-fragments3.md#encoding-and-reconstruction) · [Commit proofs](discover-fragments3.md#placement-and-durability) · [Slot and digest handling](discover-fragments3.md#literal-slot-dependencies) · [Recovery](discover-fragments3.md#recovery-and-reclamation) |
| Current 2+1 | Retains the D8 rule and layout inventory. [D8](discover-fragments3.md) |

**Open alpha 2.0 decision.** Choose the publication threshold for an MDS
2+2 stripe. Two durable independent rows are decodable, three tolerate one
further loss, and four tolerate two. [D8 commit proof](discover-fragments3.md#placement-and-durability) ·
[Anvin §3](https://www.kernel.org/pub/linux/kernel/people/hpa/raid6.pdf)

**Scope and NOTRUN.** Read the existing EFS graph, D8 at the pinned base
and the pinned span writer, plus the linked upstream licence, API, equations
and benchmark sections. D8 blob `ec6e20d7de33977f547130e1f8af3e9ddf961c77`.
The FAST ’08 PDF used for the bar readings has SHA-256
`e4193a34f15d7fa64a82c98f550d54664541918c6bce3c102311ce20283da8b6`.
Coverage excludes a fresh D8 source-wide audit, Ceph raw timing data,
SIMD assembly, other XOR array codes (such as RDP and EVENODD), and
stored-format samples. NOTRUN for codec benchmarks, builds, EFS runtime
tests, cluster/host work and measured small-write amplification. This is
a reading result. The local documentation gate is reported in #776.
