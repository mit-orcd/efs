# K275 · Who asks for the ten rename requests?

**Four RPCs serve kernel LOOKUPs. The other six come from the mount inside one FUSE RENAME.** The kernel resolved the common parent twice and the old and new names once each. It sent no FUSE GETATTR during any of these renames. All three GETATTR RPCs addressed the same parent. The sequence was identical after a listing and on the second rename of the same file.

EFS `v1.0.2-alpha` at `4cdd730c418fd956f6159bcb3577854b9510a452`. Three `efsd` processes on fcstor012, one `efs-fuse` mount at a time on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. Fresh stores, TCP ports 24230–24232. Two series of two renames, all four successful. No rates were measured. These samples use absolute paths as in the earlier B1 test. The directory-descriptor workload in step 2 avoids walking the full path.

## Count and evidence

| Mount | Rename | Parent | FUSE unique IDs in order | LOOKUP | GETATTR | RENAME_AT | All |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| fresh | 1 | 2108 | 10, 12, 14, 16, 18 | 6 | 3 | 1 | 10 |
| fresh | 2 | 2108 | 20, 22, 24, 26, 28 | 6 | 3 | 1 | 10 |
| listed | 1 | 2651 | 22, 24, 26, 28, 30 | 6 | 3 | 1 | 10 |
| listed | 2 | 2651 | 32, 34, 36, 38, 40 | 6 | 3 | 1 | 10 |

`fresh` means no listing on that mount. `listed` means one `os.listdir` before the first rename. The listed log shows the READDIR requests with IDs 16 and 18 before ID 22. The second operation in each case moved the same file to a third, previously absent name. Each mount has its own ID sequence. The first four IDs in each row correspond to positions 1–4, the fifth to positions 5–10. The first parent was 2108 and the second was 2651. The fresh sends all went to 24232. After listing, the two lookups on the top directory went to 24232 and the other eight to 24230.

## Ordered trace of the first rename

File names in this table are relative to `src/client/`. “Needed” refers to the information or action required for this rename under the present FUSE and EFS contracts. It does not establish the minimum number of round trips achievable by a different implementation.

| Position | EFS request | Who asks | File and function | Needed for correct rename |
| --- | --- | --- | --- | --- |
| 1 | LOOKUP · case-fresh | Kernel FUSE LOOKUP 10 on the top directory (inode 1). First resolution of the parent directory. | `efs_fuse/ll_run.c:47–75 ll_lookup` → `efs_fuse/lookup.c:316,377 efs_fuse_lookup_at` | yes |
| 2 | LOOKUP · case-fresh | Kernel FUSE LOOKUP 12 on the top directory (inode 1). The other pathname resolves the same directory again. | `efs_fuse/ll_run.c:59 ll_lookup` → `efs_fuse/lookup.c:377 efs_fuse_lookup_at` | yes |
| 3 | LOOKUP · old0000 | Kernel FUSE LOOKUP 14 on 2108. Existing source. | `efs_fuse/ll_run.c:59 ll_lookup` → `efs_fuse/lookup.c:377 efs_fuse_lookup_at` | yes |
| 4 | LOOKUP · new0000 | Kernel FUSE LOOKUP 16 on 2108. Absent target, answered ENOENT. | `efs_fuse/ll_run.c:59 ll_lookup` → `efs_fuse/lookup.c:377 efs_fuse_lookup_at` | yes |
| 5 | GETATTR · 2108 | Mount inside FUSE RENAME 18. Refresh the source parent for write and search access checks. | `efs_fuse/release.c:135–140 efs_fuse_rename_at` → `ops.c:1685–1696 efs_client_stat_refresh` | yes |
| 6 | LOOKUP · old0000 | Mount inside 18. Get the source for the sticky-bit check and supply its inode to rename. | `efs_fuse/release.c:141–146,156 efs_fuse_rename_at` → `inode_rpc.c:2001 efs_client_rpc_lookup` | yes |
| 7 | GETATTR · 2108 | Mount inside 18. The destination parent goes through the same access check, even when identical. | `efs_fuse/release.c:147–152 efs_fuse_rename_at` → `ops.c:1691 efs_client_stat_refresh` | not decided |
| 8 | LOOKUP · new0000 | Mount inside 18. Record absence of a destination victim for the conditional rename. | `ops.c:2351 efs_client_rename_at` → `ops.c:2304–2320 victim_observe` → `inode_rpc.c:1920–1936 efs_client_victim_lookup` | yes |
| 9 | RENAME_AT | Mount inside 18. Send the namespace mutation. | `ops.c:2355 efs_client_rename_at` → `inode_rpc.c:4157 efs_client_rpc_rename_at` | yes |
| 10 | GETATTR · 2108 | Mount inside 18. Refresh cached parent attributes after commit, once for this shared parent. | `ops.c:2418–2424 efs_client_rename_at` → `ops.c:1691 efs_client_stat_refresh` | no |

* The first two LOOKUPs have identical names and parent IDs. They are two distinct kernel requests. The log cannot label which copy corresponds to which pathname. The lookup callback resolves each normal name authoritatively, including the parent search check. Local namespace rows alone cannot prove the binding after a peer rename (`efs_fuse/lookup.c:375–391`). Entry timeout is zero (`lookup.c:22`). The LOOKUP sender is `inode_rpc.c:1948–1961 efs_client_rpc_lookup_parent`.
* `efs_fuse/main.c:339–348 ll_rename` calls `efs_fuse/ll_run.c:286–301 ll_rename_run`, which enters `efs_fuse_rename_at`. Position 7 repeats the same parent read. The measurements do not decide whether the first access snapshot can be reused safely across concurrent changes.
* The test directory was mode 0700. `efs_fuse/support.c:1074–1085 check_sticky_name` returns immediately without a lookup when the sticky bit is clear. Position 8 comes from victim observation. An absent name produces an empty victim. A stale victim can force a new observation (`ops.c:2347–2363`).
* Position 10 is best effort. Its result is discarded and the rename is already committed. “No” is limited to the success of this call. This read also serves future cache users, whose behavior without it was not tested.

## How to verify and repeat

On a setup mount I created `case-fresh/old0000` and `case-listed/old0000`. After detaching it I opened one new debug mount per case. With the optional listing outside the window, I used `os.rename` on absolute names from `old0000` to `new0000` and then to `end0000`. Each final listing contained exactly `end0000`.

```sh
EFS_RPC_PROF=1 EFS_DEEP_PATH_PROF=1 EFS_OPID_TRACE=1 EFS_OPID_TRACE_VERBOSE=1 EFS_DCACHE_TRACE=1 \
  "$B/efs-fuse" 10.1.223.66:24230 "$mountpoint" -f -d >"$label.fuse.log" 2>&1
# The supervisor attaches only to that mount child
strace -f -yy -ttt -T -x -s 112 -e trace=write,writev,sendmsg,sendto -o "$label.strace" -p "$mount_pid"
```

The debug log identifies FUSE requests and replies. It does not, by itself, enumerate all the outgoing RPCs inside RENAME. I matched the log writes to successful TCP sends on the mount’s own three service ports. `results.jsonl` records the application intervals and log byte offsets. `fresh.fuse.log`, `listed.fuse.log`, `fresh.strace` and `listed.strace` are the evidence. The local `nextc/renames.py` checks all 40 sends, including frame lengths, names and parent IDs, and writes `nextc/rename/attribution.json` with trace line numbers. Each request was a single complete send. There were no other TCP sends in the two recordings.

The fifth header byte identifies LOOKUP (43), GETATTR (47) or RENAME_AT (87). The request structures distinguish parent/name from inode (`include/efs/protocol.h:84,88,135,1362–1366,1420–1423`, `src/common/protocol.c:92–124`). The tool observes the five callbacks and the request sequence. The source assigns the six internal calls to specific checks. This does not prove the sequence for sticky directories, overwrites, retries, other kernels or contended renames.

Use the [run instructions and path list](paths.md) for checkout, new dated run names, binary hashes and release. The commands below identify the original cases. Wait for both exit markers, detached mounts and free ports before starting the next one.

```sh
python3 -B nextc/launch.py rename start
python3 -B nextc/launch.py rename status
```

Server evidence under `fcstor012:/data1/11/astra-rename-20261229c/` and client evidence under `fstor007:/data1/efs/runs/astra-rename-20261229c/`.
