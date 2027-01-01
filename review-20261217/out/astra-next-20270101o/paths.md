# Package O · Retained evidence

Local root on the Mac is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexto`. The measurement directory contains the scripts and logs. Report mirrors are in `pages/`. The only repository outputs are these six requested Markdown files. No commits.

## [O1](o1-sites.md)

No host, port or cluster. The unmodified source snapshot is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexto/orig` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Search results are `o1/search.txt` and `o1/conversions.txt`. The page generator is `report1.py` with `book.py`.

## [O2](o2-line.md)

The only extra build is `/home/erbmi1/orcd/scratch/efs/astra-o-build-fstor007-20270101o` on fstor007 (physical path `/orcd/scratch/orcd/001/erbmi1/efs/astra-o-build-fstor007-20270101o`). It holds the source, private index, build.log, build.exit, diffstat.txt, instrument.diff, applied.diff and efs-fuse. The build screen was `astra-o-build-fstor007-20270101o`. SHA-256 of the logging executable is `28222a69877d14f1839f5b37469044f4c438d82c937d5f43df5f300796667eae`. Existing binaries are in `/home/erbmi1/orcd/scratch/efs/astra-l-build-fstor007-20261231l` and `/home/erbmi1/orcd/scratch/efs/astra-l-build-fcstor012-20261231l` on their respective hosts.

The local root holds `instrument.diff` and the actual `applied.diff` with the scripts. See `o2/build`, `o2/buildstate`, `o2/diffstat.txt` and their transcripts. The drivers are `track.py`, `remote.py`, `launch.py`, `watch.py`, `gather.py`, `excerpt.py` and `control.py`. `readout.py` and the numbered report scripts reduce the measurements. Tracker receipts are in `ledger/`. Window snapshots were taken before the follow-up decision. Final snapshots, when collected, are under `final/client` and `final/server` in each local run directory.

### O2 · astra-o-o2-20270101o

- fcstor012 used TCP 24320–24322 for the members and 24323 for the supervisor. The run directory is `/data1/06/astra-o-o2-20270101o`. The stores are `/data1/06/astra-o-o2-20270101o/n1`, `/data1/06/astra-o-o2-20270101o/n2` and `/data1/06/astra-o-o2-20270101o/n3`. Member logs, launch records, `member.jsonl`, `*.status`, `*.raft` and `*.raft.json` remain in the run directory.
- fstor007 has `/data1/efs/runs/astra-o-o2-20270101o` and `/data1/efs/mounts/astra-o-o2-20270101o-measured`. The full helper recordings are `/data1/efs/runs/astra-o-o2-20270101o/fuse.bin` and `/data1/efs/runs/astra-o-o2-20270101o/rpc.bin`. The log is `/data1/efs/runs/astra-o-o2-20270101o/measured.fuse.log`. Writer counts, successful open timestamps, failures, memory, time origins and matched callbacks and requests are in the same run directory. The two screen names use the run name followed by `-client` and `-server`.
- Local directory `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexto/o2` contains the transport scripts and transcripts, `checkout.log`, `watch.log`, `window/client` and `window/server`. Each side's `inventory.json` lists the original files and byte sizes. The binary request streams stay on fstor007. Their error excerpts, the 24 writer logs, `errors-*.csv`, `opens-*.bin`, `memory.csv` and mount log are in `window/client`. Derived tables are `minutes.csv`, `sites.csv`, `periodic.csv`, `leaders-window.csv` and, where errors occurred, `errors.csv` and `matches.csv`. The `stage-*` files preserve the exact code and launch environment for this run.

## [O3](o3-sooner-later.md)

Both runs used the O2 build. The local driver was `short.py`. D stored `slab.csv` in its client run directory. See `o2/stop.log` and `o2/stop-verified.log` for the original path comparison and the successful shutdown, and `o3c/stop.log` for the next shutdown. The measured streams, directories and stores are retained.

### O3C · astra-o-o3c-20270101o

- fcstor012 used TCP 24330–24332 for the members and 24333 for the supervisor. The run directory is `/data1/08/astra-o-o3c-20270101o`. The stores are `/data1/08/astra-o-o3c-20270101o/n1`, `/data1/08/astra-o-o3c-20270101o/n2` and `/data1/08/astra-o-o3c-20270101o/n3`. Member logs, launch records, `member.jsonl`, `*.status`, `*.raft` and `*.raft.json` remain in the run directory.
- fstor007 has `/data1/efs/runs/astra-o-o3c-20270101o` and `/data1/efs/mounts/astra-o-o3c-20270101o-measured`. The full helper recordings are `/data1/efs/runs/astra-o-o3c-20270101o/fuse.bin` and `/data1/efs/runs/astra-o-o3c-20270101o/rpc.bin`. The log is `/data1/efs/runs/astra-o-o3c-20270101o/measured.fuse.log`. Writer counts, successful open timestamps, failures, memory, time origins and matched callbacks and requests are in the same run directory. The two screen names use the run name followed by `-client` and `-server`.
- Local directory `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexto/o3c` contains the transport scripts and transcripts, `checkout.log`, `watch.log`, `window/client` and `window/server`. Each side's `inventory.json` lists the original files and byte sizes. The binary request streams stay on fstor007. Their error excerpts, the 24 writer logs, `errors-*.csv`, `opens-*.bin`, `memory.csv` and mount log are in `window/client`. Derived tables are `minutes.csv`, `sites.csv`, `periodic.csv`, `leaders-window.csv` and, where errors occurred, `errors.csv` and `matches.csv`. The `stage-*` files preserve the exact code and launch environment for this run.

### O3D · astra-o-o3d-20270101o

- fcstor012 used TCP 24340–24342 for the members and 24343 for the supervisor. The run directory is `/data1/06/astra-o-o3d-20270101o`. The stores are `/data1/06/astra-o-o3d-20270101o/n1`, `/data1/06/astra-o-o3d-20270101o/n2` and `/data1/06/astra-o-o3d-20270101o/n3`. Member logs, launch records, `member.jsonl`, `*.status`, `*.raft` and `*.raft.json` remain in the run directory.
- fstor007 has `/data1/efs/runs/astra-o-o3d-20270101o` and `/data1/efs/mounts/astra-o-o3d-20270101o-measured`. The full helper recordings are `/data1/efs/runs/astra-o-o3d-20270101o/fuse.bin` and `/data1/efs/runs/astra-o-o3d-20270101o/rpc.bin`. The log is `/data1/efs/runs/astra-o-o3d-20270101o/measured.fuse.log`. Writer counts, successful open timestamps, failures, memory, time origins and matched callbacks and requests are in the same run directory. The two screen names use the run name followed by `-client` and `-server`.
- Local directory `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexto/o3d` contains the transport scripts and transcripts, `checkout.log`, `watch.log`, `window/client` and `window/server`. Each side's `inventory.json` lists the original files and byte sizes. The binary request streams stay on fstor007. Their error excerpts, the 24 writer logs, `errors-*.csv`, `opens-*.bin`, `memory.csv` and mount log are in `window/client`. Derived tables are `minutes.csv`, `sites.csv`, `periodic.csv`, `leaders-window.csv` and, where errors occurred, `errors.csv` and `matches.csv`. The `stage-*` files preserve the exact code and launch environment for this run.

## [O4](o4-after.md)

O4 reused D on ports 24340–24343 with no new store. The plain mount directory is `/data1/efs/mounts/astra-o-o3d-20270101o-plain` on fstor007. Its client run directory `/data1/efs/runs/astra-o-o3d-20270101o` retains the checker `follow.py`, `same-paths.report.json`, `plain-paths.report.json`, four `*-names.csv` files, `plain.fuse.log` and the measured log. Both mounts detached. The original directory on fcstor012 is `/data1/06/astra-o-o3d-20270101o`. The server records include `same-*` and `plain-*` Raft views.

Local copies are in `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexto/o3d/final`. The path comparison is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexto/o4/paths.csv`. See `o4/checkout.log`, `o3d/after-verified`, `o4/stop.log` and `o4/releases.log`. Local `o2`, `o3c` and `o3d` each have `leaders-final.csv` and final inventories. `final-check.log` in the local root records the audit.

## Final state

All nine member processes exited normally. The four mounts detached. Ports in the three assigned ranges were checked clear and no tracker holds remained. All stores, logs, mount directories, binary traces and build files are retained. The tracker ledger directory is `/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nexto/ledger`.

| Hold | Host | Release receipt |
| --- | --- | --- |
| o2 | fcstor012 | 1798800925145532000-release.json |
| o2 | fstor007 | 1798800925147758000-release.json |
| o3c | fcstor012 | 1798803857701701000-release.json |
| o3c | fstor007 | 1798803857704119000-release.json |
| o3d | fcstor012 | 1798806761385233000-release.json |
| o3d | fstor007 | 1798806761387862000-release.json |
| o4 | fcstor012 | 1798806829204537000-release.json |
| o4 | fstor007 | 1798806829206711000-release.json |
