# Truncate capture validation (local preparation only)

`capture.py` validates a **frozen JSON export after workers join**. It is a
separate EBUSY schema helper coordinated with the ENOMEM diagnostic owner.
There is no truncate producer, live mapping reader, file opener, launcher,
cleanup operation, or reproduction classifier here. Full-client hookup,
Linux qualification and natural EBUSY reproduction are NOTRUN.

Call `parse_capture(payload_bytes, expected_identity)`; malformed, incomplete,
lossy and mismatched captures raise `CaptureError`, including under `python -O`.
Do not convert that exception into a successful trial. Workload failures and
their denominators remain separate and must be preserved by the caller.
The input is at most 1 MiB and contains at most 1024 spans, including envelopes.
The returned object is detached from the input bytes. Unknown and duplicate
JSON keys, nonfinite numbers and boolean integers are refused.

The supervisor must independently verify the following identity, supply it as
`expected_identity`, and check producer exit/join itself. A capture's own
`joined` or identity fields are claims, not proof. The parser cannot establish
trusted provenance merely by comparing values provided by the same producer.

| Identity field | Representation |
| --- | --- |
| nonce | 32 lowercase hex; fresh per capture |
| producer_instance | 32 lowercase hex; fresh per producer |
| build_digest | 64 lowercase hex; SHA256 of the frozen build-input manifest |
| source_digest | 64 lowercase hex; SHA256 of the frozen source/input manifest |
| process_start_digest | 64 lowercase hex; SHA256 of the supervisor's process-start identity record |
| pid | integer in 1..2147483647; never sufficient alone |

The supervisor separately pins the exact producer binary SHA256 and binds it
to the build-input digest; embedding a binary hash inside that same binary
would be circular. The manifest and process-start identity record must have a single agreed byte
encoding before hookup. This helper does not define a manifest builder or
claim that any existing ENOMEM export already implements this schema.

The exact top-level v1 fields are `schema` (integer 1), `identity`, `joined`
(true), `operations_started`, `operations_finished`, `spans_started`,
`spans_finished`, `losses`, and `spans`. Started/finished counts must match the
actual envelope/span counts. A zero-operation capture cannot qualify.
`losses` has exactly `capacity`, `contention`, `sequence`, `depth`, `clock`,
`inconsistent`, `incomplete`, all integer zero. Nonzero counters are refused,
not silently ignored. A future exporter must report producer losses faithfully.

Each span has exactly the keys in `SPAN_KEYS` in `capture.py`:

- `id`, `operation_id`, `inode`: positive unsigned 64-bit integers. Span IDs
  are unique within the capture. One immutable operation ID identifies one
  envelope and its phases; the complete identity includes capture/producer.
- `phase`: `operation`, `access`, `flush`, `refresh`, `report`, `getattr`,
  `setattr`, or `invalidate`. Envelopes have `parent_id=0`; phases name their
  envelope's span ID and match its inode and effective deadline.
- `attempt`: positive only for GETATTR/SETATTR, zero otherwise. The same
  phase/attempt cannot occur twice in one operation.
- `begin_ns`, `end_ns`: unsigned host-local monotonic nanoseconds. End cannot
  precede begin. Phases fit inside their envelope and cannot overlap each
  other. Different operations may overlap and share an inode or timestamps.
- `deadline_ms`: positive absolute monotonic milliseconds or null for absent.
  Remaining begin/end milliseconds must equal max(0, deadline minus the
  corresponding timestamp divided by 1000000 with integer truncation).
  An absent deadline requires null remaining fields; expired is integer zero.
- `result_domain`: `errno` for the operation envelope (final negative FUSE
  errno or zero), `efs_rc` for RPC/flush/access phases (raw signed internal rc),
  `void` for invalidation (result zero). `result` is a signed nonpositive
  32-bit integer. `state` must be `complete`.

This version checks structural consistency only. It does **not** prove that
all expected phases were emitted, validate control-flow phase order, map raw
status to final errno, compare across host clocks, identify wire mutation IDs,
or correlate a syscall. It therefore cannot label a natural reproduction or
server SETTLE cause. Missing producer hooks, nested-operation parent links,
retry-attempt sequencing and wire IDs require a reviewed producer/schema
extension before those claims. A live mmap snapshot must use the separately
reviewed atomic reader protocol; never feed torn plain reads into this parser.

Run the deterministic controls from repository root:

```sh
python3 tests/test_truncate_capture.py
python3 -O tests/test_truncate_capture.py
```

Tests use synthetic in-memory records, including 1024 overlapping operation
envelopes and overflow rejection. They write no payloads or runtime captures.
They do not exercise actual concurrent writers/readers or Linux lifecycle.
Ownership/lease admission, no-follow file access, byte-exact export integrity,
normal unmount, and safe owner cleanup remain the shared launcher's gates.
