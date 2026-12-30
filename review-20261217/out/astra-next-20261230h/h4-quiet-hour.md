# H4 · A quiet hour after HASHED

**Member 1 published nothing and wrote zero catalogue bytes in the quiet hour. Its only traced file writes were 159,415 bytes to its own log.** One subsequent create in `small` caused a publication that rewrote that directory's name index and retained the other 65 name-index files.

| Minute | Publications | Bytes written, all files | Of which under temporary names | Bytes kept from the generation before |
| --- | --- | --- | --- | --- |
| 1–60 combined | 0 | 159,415 log only, 0 catalogue | 0 | 73,255,558 remained current¹ |

¹ The same 331-file view stayed current throughout. There was no successor generation during the hour, so no bytes were transferred into a new view. The file total excludes sockets and other non-file descriptors. Under [G4's publication accounting](../astra-next-20261230g/g4-catalogue-hour.md) the hourly total is **0 bytes** on this member. The extra 159,415 bytes are 155,465 from write and 3,950 from writev to `start-n1.log`. No conclusions are drawn about the two untraced members.

## One create after the hour

| Interval | Publications | Catalogue bytes written | Temporary sort bytes | Bytes reused from previous view |
| --- | --- | --- | --- | --- |
| First publication after create 60,001 in small | 1 | 147,366,209 | 114,351,680 | 38,802,231 |

The new generation became current 60.861 s after the server received the change notification. It issued 8,848 successful pwrite64 calls. Of the total, 77.60% went to `.tmp` paths under the G4 convention. A separate `0001.d.copy` write of 312 bytes is included in the total. Counting that as temporary too would give 114,351,992 bytes.

Only `0939.n` changed among the name indexes. Its 480,008 written bytes equal 60,001 eight-byte positions. The 65 unchanged indexes retained 70,024 positions, including the 70,022 names in `spread`. In all, 324 files kept their names and inodes. The seven replaced files were `0939.a`, `0939.d`, `0939.i`, `0939.n`, `0939.r`, `0001.d` and the manifest. The change therefore also incurred parent and generation metadata work.

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F and G. Ports 24200–24202. The first two fcstor003 launches ended before any workload. I used the original F/G client on fstor007 after checking for release holds. The brief said three directories but specified two names and sizes, followed by an hour without calls on the mount. I used both specified directories, one writer and one mount. H2 and H3 had ended before this hour.

I filled `small` with 60,000 exclusive empty creates and then `spread` with 70,000. I read the final fill create and then added one name every ten minutes. The server still reported layout 1 at minute 210 and first reported HASHED (2) at minute 220, on name 70,022. I used the retained F probe-capable member binary with the gate absent, and enabled `EFS_QUERY_STAGE_TRACE=1` only on member 1. After the final probe I waited 60.733 seconds for the view to reflect all 130,024 positions, including both directory names. This kept the probe's own publication outside the quiet window.

The server timed 3600.004016 monotonic seconds, 22:10:20.512 to 23:10:20.516 UTC on 30 December 2026. Both directory handles stayed open and the writer issued no filesystem calls on the mount during the interval. The tracker outage interrupted the Mac's status polling. The existing screen sessions continued and recorded all 22 probes. No workload restarted.

I matched successful `current.new` renames to the current-view inventories and checkpoint log. An independent pass through the trace counted completed calls by file and window, joining unfinished records. All catalogue operations occurred after the hour. No failed or unmatched catalogue calls were found. Bytes measure syscall returns, including overwrites. Reuse requires the same name and inode in successive views.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nexth/series.py idle >nexth/idle.log 2>&1
```

The server supervisor ran

```sh
strace -f -y -ttt -T -s 0 -e trace=write,writev,pwrite64,pwritev,pwritev2,rename,renameat,renameat2,mkdir,mkdirat,copy_file_range,sendfile -o /data1/05/astra-h-idle-20261230h/idle.trace -p 3900948
```

The Mac resumed only status collection after the tracker recovered, then verified the retained files.

```sh
python3 -Bu nexth/series.py +idle >nexth/idle-monitor.log 2>&1
python3 -B nexth/remote.py fcstor012 verify-idle
python3 -B nexth/remote.py fcstor012 idle-files
python3 -B nexth/report4.py
```
