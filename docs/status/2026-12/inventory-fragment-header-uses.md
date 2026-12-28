# Fragment record and filename inventory

Source base: `fc76d414e1`. Scope: `src/server`, `src/data`, `src/common`, `src/client`, and `include/efs`. Line numbers refer to that base.

## Fragment record length and fields

The on-disk fragment header is the I25 record at the start of the 4 KiB tail page. The table includes the record's serialized fields, the expected identity used to verify them, and arithmetic involving the containing page. RPC framing has its own headers.

| Constant or field | File and line | Use |
| --- | --- | --- |
| Record bytes, version, kind, coding profile | `include/efs/frag_record.h:42–46` | Defines 128 bytes, version 3, chunk and segment kind values, and fixed 2+1 profile. |
| Identity fields | `include/efs/frag_record.h:48–57` | Declares the host representation used to encode and verify record identity. |
| `EFS_FRAG_RECORD_BYTES` | `include/efs/frag_record.h:63` | Specifies the encoder output buffer extent. |
| Magic | `src/common/frag_record.c:6` | Defines the eight-byte record marker. |
| Object, generation, payload length, fragment index | `src/common/frag_record.c:10–11` | Requires nonzero object, generation and payload length and an in-range fragment index. |
| Kind, coding profile, chunk index | `src/common/frag_record.c:13–16` | Selects kind and checks profile. Requires zero chunk index for segments. |
| `EFS_FRAG_RECORD_BYTES` | `src/common/frag_record.c:22, 26` | Declares output extent and zeroes the entire record, including reserved bytes. |
| Magic | `src/common/frag_record.c:27` | Writes the eight-byte marker. |
| `EFS_FRAG_RECORD_VERSION` | `src/common/frag_record.c:28` | Writes version at offset 8. |
| `kind` | `src/common/frag_record.c:29` | Writes kind at offset 10. |
| `EFS_FRAG_RECORD_BYTES` | `src/common/frag_record.c:30` | Writes the serialized record size at offset 12. |
| `EFS_FRAG_RECORD_BYTES` | `src/common/frag_record.c:49` | Compares supplied buffer length against the minimum record size. |
| Magic, version | `src/common/frag_record.c:51` | Compares marker and version to the expected values. |
| Record bytes, reserved | `src/common/frag_record.c:52–53` | Compares serialized size with the constant and reserved regions with zero. |
| `kind` | `src/common/frag_record.c:55–57` | Reads kind and accepts the chunk and segment values. |
| Bound digest | `src/common/frag_record.c:58–60` | Reads and compares the digest at offset 88 with the digest of the preceding bytes. |
| `space` | `src/common/frag_record.c:31` | Writes the field at offset 16. |
| `space` | `src/common/frag_record.c:63` | Reads the field at offset 16 into the decoded identity. |
| `space` | `src/common/frag_record.c:95` | Compares the decoded value with the expected identity. |
| `fragment_index` | `src/common/frag_record.c:32` | Writes the field at offset 20. |
| `fragment_index` | `src/common/frag_record.c:64` | Reads the field at offset 20 into the decoded identity. |
| `fragment_index` | `src/common/frag_record.c:99` | Compares the decoded value with the expected identity. |
| `object` | `src/common/frag_record.c:33` | Writes the field at offset 24. |
| `object` | `src/common/frag_record.c:65` | Reads the field at offset 24 into the decoded identity. |
| `object` | `src/common/frag_record.c:96` | Compares the decoded value with the expected identity. |
| `generation` | `src/common/frag_record.c:34` | Writes the field at offset 32. |
| `generation` | `src/common/frag_record.c:66` | Reads the field at offset 32 into the decoded identity. |
| `generation` | `src/common/frag_record.c:97` | Compares the decoded value with the expected identity. |
| `chunk_index` | `src/common/frag_record.c:35` | Writes the field at offset 40. |
| `chunk_index` | `src/common/frag_record.c:67` | Reads the field at offset 40 into the decoded identity. |
| `chunk_index` | `src/common/frag_record.c:98` | Compares the decoded value with the expected identity. |
| `payload_len` | `src/common/frag_record.c:36` | Writes the field at offset 44. |
| `payload_len` | `src/common/frag_record.c:68` | Reads the field at offset 44 into the decoded identity. |
| `payload_len` | `src/common/frag_record.c:101` | Compares the decoded value with the expected identity. |
| `coding_profile` | `src/common/frag_record.c:37` | Writes the field at offset 48. |
| `coding_profile` | `src/common/frag_record.c:69` | Reads the field at offset 48 into the decoded identity. |
| `coding_profile` | `src/common/frag_record.c:100` | Compares the decoded value with the expected identity. |
| Payload digest | `src/common/frag_record.c:38` | Writes the payload sum at offset 56. |
| Bound digest | `src/common/frag_record.c:39` | Writes the digest of the first 88 bytes at offset 88. |
| Kind, identity, payload digest | `src/common/frag_record.c:62, 71–76` | Stores decoded kind, validates and optionally returns the identity, and optionally copies out the payload digest. |
| Record length, fields | `src/common/frag_record.c:91` | Passes supplied length to the parser and receives decoded identity and payload digest. |
| `kind` | `src/common/frag_record.c:94` | Compares decoded kind with expected kind. |
| Payload digest | `src/common/frag_record.c:107–108` | Copies the decoded sum to the verifier caller. |
| `rec_len` | `src/common/frag_record.c:117` | Passes supplied record extent to record verification. |
| `payload_len` | `src/common/frag_record.c:120` | Compares payload buffer length with the expected identity field. |
| Payload digest | `src/common/frag_record.c:122–129` | Compares computed payload sum with the recorded sum and optionally returns the recorded sum. |
| 4 KiB tail page | `src/server/store.c:736–737` | Checks minimum size and alignment, then subtracts the page to obtain payload bytes. |
| Identity fields | `src/server/store.c:782–790` | Writes chunk kind, export ID, inode, thread-local generation, chunk index, fragment index, payload length and coding profile into the identity. |
| Space, object, chunk index, fragment index, generation, payload length | `src/server/store.c:809–811` | Reads expected identity fields for refusal telemetry. |
| `EFS_FRAG_RECORD_BYTES` | `src/server/store.c:834` | Sizes the GC record buffer. |
| 4 KiB tail page | `src/server/store.c:852–853` | Derives payload length and record offset from the file size. |
| `sizeof(rec)` | `src/server/store.c:860, 863, 866` | Reads the record at the payload boundary and compares the number of bytes read with the record size for accounting and error handling. |
| Identity, record length, payload digest | `src/server/store.c:880–888` | Builds expected identity with file-derived payload length, verifies the record and compares its digest with the GC request sum. |
| 4 KiB tail page | `src/server/store.c:1184` | Derives payload bytes for inode GC. |
| 4 KiB tail page | `src/server/store.c:1353` | Derives payload bytes when tallying an inode directory. |
| 4 KiB tail page | `src/server/store.c:1506` | Adds one page to the read allocation when a record was requested. |
| 4 KiB tail page, `EFS_FRAG_RECORD_BYTES` | `src/server/store.c:1518, 1520` | Requires a full page after the aligned payload and copies the record prefix. |
| Record pointer | `src/server/store.c:1540` | Carries the record to the write routine. |
| 4 KiB tail page | `src/server/store.c:2598` | Checks file size and derives payload bytes for recovery proof. |
| Payload length, record length, payload digest | `src/server/store.c:2615–2621` | Sets expected payload length, verifies with the bytes after the payload as the available record extent, and compares the returned sum with the computed and optional expected sums. |
| Identity fields | `src/server/store.c:2641, 2645` | Builds expected chunk identity for recovery with a provisional zero payload length and passes it to the proof routine. |
| 4 KiB tail page | `src/server/store.c:2862` | Includes a tail page in write allocation when a record is present. |
| 4 KiB tail page, `EFS_FRAG_RECORD_BYTES` | `src/server/store.c:2906, 2911–2913` | Allocates the tail buffer, copies the record and zeros the remainder. |
| 4 KiB tail page | `src/server/store.c:2921, 2929` | Uses a whole tail page in the write vector and includes it in completed byte count. |
| 4 KiB tail page, `EFS_FRAG_RECORD_BYTES` | `src/server/store.c:2962–2967` | Zeros the remainder of the bounce allocation, copies the record after the aligned payload, and writes the full allocation. |
| `EFS_FRAG_RECORD_BYTES` | `src/server/store.c:3066, 3072–3073` | Sizes the read buffer for the record and requests it alongside the payload. |
| Identity, payload length, record length, payload digest | `src/server/store.c:3079–3088` | Builds expected identity, passes the complete record size or zero to verification, checks data payload length and returns the record checksum on success. |
| 4 KiB tail page | `src/server/store.c:3324` | Uses payload bytes for startup usage accounting if the stored size has the fragment layout. |
| `EFS_FRAG_RECORD_BYTES`, identity, payload digest | `src/server/store.c:3552, 3554–3570` | Sizes the write record, supplies or computes the payload sum, builds the identity, encodes and hands the record to the write routine. |
| `SG_TAIL` | `src/server/segment_store.c:51` | Defines the 4096-byte tail page. |
| Identity fields | `src/server/segment_store.c:149–156` | Writes segment kind, pack group, segment ID, generation, fragment index, payload length and profile. Zero initialization sets chunk index to zero. |
| `EFS_FRAG_RECORD_BYTES`, identity, payload digest | `src/server/segment_store.c:163–169` | Reads a record-sized prefix from the payload boundary, sets expected identity, verifies using the read byte count, and returns the record sum. |
| `SG_TAIL`, identity, payload digest | `src/server/segment_store.c:196–202, 216–217` | Adds tail bytes to the write size, zeroes the page, encodes the record with the supplied sum and writes the full buffer. |
| `SG_TAIL` | `src/server/segment_store.c:355–356` | Checks page-sized geometry before subtracting the tail from a replaced copy’s accounted size. |
| `SG_TAIL`, payload digest | `src/server/segment_store.c:427–431` | Compares file size with payload plus tail and compares verified record sum with the audit sum. |
| Payload digest | `src/server/segment_store.c:504–510` | Reads and verifies the record, then compares its sum with the payload hash. |
| `SG_TAIL` | `src/server/segment_store.c:548–549` | Checks file size and subtracts the tail to tally payload bytes. |
| `SG_TAIL` | `src/server/segment_store.c:575–576` | Checks file size and subtracts the tail when releasing disk accounting. |
| `SG_TAIL` | `src/server/segment_store.c:577–578` | Checks file size and subtracts the tail when accumulating removed payload bytes. |
| Identity fields | `src/server/segment_store.c:638–641` | Builds expected segment identity with provisional zero payload length and passes it to recovery proof. |

## Fragment filenames

Chunk paths use `<root>/data/exports/<export>/<s4>/<s3>/<s2>/<s1>/<s0>/<chunk >> 10>/<chunk>.<fragment>.<generation>`. All numeric parts are decimal. The inode is split into five four-digit groups, most significant first. Segment paths use `<root>/data/segments/g<pack-group>/<bucket>/<segment-id>.<generation>.<fragment>`. The bucket is the low 12 bits of the segment ID as three lowercase hex digits. The common codec defines a separate 70-character basename and has no callers in the surveyed directories.

| Function | File and line | Name parts in order | Operation |
| --- | --- | --- | --- |
| `format_ino_chunk_dir` | `src/server/store.c:379–405` | Root, `data/exports`, export ID, inode groups, chunk bucket | Builds parent path using the fast append path or bounded formatting fallback. |
| `path_append_frag` | `src/server/store.c:413–423` | Decimal chunk index, fragment index, generation, separated by dots | Builds the basename using the thread-local generation. |
| `fragment_path_at` | `src/server/store.c:441–444` | Decimal chunk index, fragment index, generation, separated by dots | Builds full path for the selected root. |
| `server_find_fragment_root` | `src/server/store.c:491–492, 500–501` | Decimal chunk index, fragment index, generation, separated by dots | Builds candidate paths on the hinted root and other roots. |
| `server_fragment_path` | `src/server/store.c:523` | Decimal chunk index, fragment index, generation, separated by dots | Builds full path on the selected write root. |
| `server_unlink_fragment_files` | `src/server/store.c:543–547` | Decimal chunk index, fragment index, generation, separated by dots | Builds the fragment path and also appends legacy `.sum` for sidecar cleanup. |
| `server_delete_fragment_if_sum` | `src/server/store.c:836–837` | Decimal chunk index, fragment index, generation, separated by dots | Builds each root’s candidate path for verified GC. |
| `recovery_frag_name` | `src/server/store.c:1084–1099` | Decimal chunk index, fragment index, generation, separated by dots | Parses three decimal components with range checks and requires a nonzero generation. |
| `gc_dead_directory` | `src/server/store.c:1173` | Decimal chunk index, fragment index, generation, separated by dots | Parses the basename to choose the object lock for whole-inode GC. |
| `recovery_chunk_path` | `src/server/store.c:2639` | Decimal chunk index, fragment index, generation, separated by dots | Builds full path from a recovery identity. |
| `recovery_walk_dir` | `src/server/store.c:2702, 2711, 2721–2734` | Decimal chunk index, fragment index, generation, separated by dots | Joins the entry to its parent, parses the basename, checks the chunk bucket and decodes export and inode directories. |
| `fragment_read_root` | `src/server/store.c:3070–3071` | Decimal chunk index, fragment index, generation, separated by dots | Builds the candidate path for verified reads. |
| `server_write_fragment_sync` | `src/server/store.c:3706–3707` | Decimal chunk index, fragment index, generation, separated by dots | Builds the write path. |
| `server_write_fragment_with_sum_sync` | `src/server/store.c:3739–3740` | Decimal chunk index, fragment index, generation, separated by dots | Builds the write path. |
| `server_storage_metadata_path` | `src/server/storage_roots.c:239–257` | Root-relative `data/exports`, export ID, five inode groups | Parses the directory prefix to classify metadata-table paths. |
| `sg_dir` | `src/server/segment_store.c:96–99` | Root, `data/segments`, `g` plus decimal pack group, three-digit hex bucket | Builds parent path on root selected by segment ID modulo root count. |
| `server_segment_path` | `src/server/segment_store.c:101–106` | 16-digit lowercase hex segment ID, lowercase hex generation, decimal fragment index, separated by dots | Builds the full path. |
| `server_segment_put` | `src/server/segment_store.c:331` | 16-digit lowercase hex segment ID, lowercase hex generation, decimal fragment index, separated by dots | Builds the path for PUT. |
| `server_segment_check` | `src/server/segment_store.c:419` | 16-digit lowercase hex segment ID, lowercase hex generation, decimal fragment index, separated by dots | Builds the path to audit. |
| `server_segment_read` | `src/server/segment_store.c:501` | 16-digit lowercase hex segment ID, lowercase hex generation, decimal fragment index, separated by dots | Builds the path to read. |
| `server_segment_payload` | `src/server/segment_store.c:547` | 16-digit lowercase hex segment ID, lowercase hex generation, decimal fragment index, separated by dots | Builds paths to tally their payload bytes. |
| `server_segment_delete` | `src/server/segment_store.c:570` | 16-digit lowercase hex segment ID, lowercase hex generation, decimal fragment index, separated by dots | Builds paths to unlink. |
| `server_segment_scan` | `src/server/segment_store.c:598, 614–616` | 16-digit lowercase hex segment ID, lowercase hex generation, decimal fragment index, separated by dots | Parses group directory and fragment basename and visits nonzero ID and generation with an in-range fragment index. |
| `server_segment_recovery_check` | `src/server/segment_store.c:637` | 16-digit lowercase hex segment ID, lowercase hex generation, decimal fragment index, separated by dots | Builds the path to prove during recovery. |
| `server_segment_recovery_scan` | `src/server/segment_store.c:671, 697–701` | 16-digit lowercase hex segment ID, lowercase hex generation, decimal fragment index, separated by dots | Parses group directory and full basename, validates the root and fields, and builds the canonical basename for an equality check. |
| `efs_fragment_name_encode` | `src/common/fragment_layout.c:29–48` | 8-digit hex export ID, 16-digit hex inode, 8-digit hex chunk, single decimal slot, 16-digit hex generation, 16 hex characters of checksum, separated by dots | Builds the basename in lowercase hex with a terminal NUL. |
| `efs_fragment_name_decode` | `src/common/fragment_layout.c:51–75` | 8-digit hex export ID, 16-digit hex inode, 8-digit hex chunk, single decimal slot, 16-digit hex generation, 16 hex characters of checksum, separated by dots | Parses the exact length and separators, lowercase hex fields and slot. Requires a nonzero generation. |
