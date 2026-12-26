# K543: two versions of the entry for the 1.0.1 release notes

Draft for [K543](../k/K543.md), Dec 24. Use one version. Neither is in the notes file yet.

## A: the repair is in 1.0.1

For "Fixed since 1.0", under "Wrong or old bytes". It is longer than its neighbours:

```markdown
**[NOT LANDED: K543]**

- **One unreadable block on a server's metadata drive damaged its metadata** ([K543](../status/k/K543.md), mount test). With 1.0,
  if the block was at one particular place, a clean-up step went on as if nothing had happened. The server then no longer found
  some entries, brought deleted ones back, held older values, and could give a new file the number of an existing file. A program
  could then read another file's contents, even of a file it was not allowed to open. 1.0.1 does not make this damage: the step
  fails, and that server takes no more metadata changes, on purpose. Its log (`STORAGE/log/efsd.log`) says so:

      kv-lsm: DIR: compaction failed (rc N) SEGMENT: this server takes no more metadata changes; stop this server and do not let it supply its metadata to another (K543)
      kv-lsm: DIR: compaction failed (rc N): this server takes no more metadata changes until it is restarted; if this line comes back, check its metadata drive

  *Do:* after the first line, stop that server and do not let it supply its metadata to another. After the second, restart it,
  and check its drive if the line comes back. The others go on while more than half are running.

  **A store already damaged under 1.0 stays damaged after the upgrade.** 1.0.1 opens it as before, and at each start prints:

      kv-lsm: DIR: level 1 segments SEGMENT and SEGMENT cover one key range: reads of this store can miss rows and return deleted ones; stop this server and do not let it supply its metadata to another (K543)

  While the block still cannot be read, the start prints this line, alone or beside the one above:

      kv-lsm: DIR: the last block of level 1 segment SEGMENT cannot be read (rc N): this server's metadata may be damaged; stop this server and do not let it supply its metadata to another (K543)

  When you upgrade, search every server's log for `(K543)` after starting the servers and **before mounting**. *Do:* stop a
  server that printed either line and leave it stopped, not even restarted with a new drive; do not let it supply its metadata to another
  server. `efs-mgmt raft-resync` does not repair it, and there is no tested way yet to rebuild it. Files that programs created
  while it led may be empty: write them again. No line at all does not prove a store sound.
```

## B: the repair is not in 1.0.1

For "Known limits". The first paragraph is the 1.0 warning (version 17) as it stands.

```markdown
- **One unreadable sector on a server's metadata drive** ([K543](../status/k/K543.md), mount test; 1.0 has it too).

  **One unreadable sector on a server's metadata drive can silently damage that server's metadata. Programs can then read the contents of another file, and writes may be affected too.** If the sector is at one particular place, a regular clean-up step goes on as if nothing had happened. Small clusters are affected too: a few hundred files are enough. **What happens.** The server no longer finds some existing entries, brings some deleted ones back and holds older values for others (shown in tests on a copy of a real server's metadata: 242 of 651 entries were no longer found). It can also give a new file the internal number of an existing file (seen on a test cluster too). **A program can then read another file's contents, even of a file it is not allowed to open.** This was seen on test clusters, in two runs with EFS 1.0 and in one with a development build. With 1.0, a program created and wrote a file while the damaged server led. While that server ran, the program read its own data. After that server was stopped, it read the contents of another existing file through its still open new file, before any call had returned an error; `fsync()` and `close()` then failed with `EIO`, and the new file was empty under its name. In one of the two runs the program had no permission for the other file (mode 0000, opening it by name failed with `EACCES`) and read its contents all the same. EFS checks permissions only when a file is opened, so by the code this applies to files of other users as well; that has not been tested. Content, size and times of the existing files stayed the same in these tests. In a test on metadata alone, without a running cluster, the healthy copy applied some writes meant for the new file to the existing file and refused others. On a test cluster of three servers the damaged server went on without an error; when it became the leader, reading 100 overwritten files failed with `EIO` (seen with a development build; the step at fault is the same in 1.0). More often in our tests the damaged server stopped taking changes instead: while it leads, reads, writes and new mounts fail, writes with `EIO` after about 30 seconds, until that server is stopped. We have not ruled out that a program can read old contents of a file without an error. **How to see it.** `efs-mgmt status` shows nothing, and EFS 1.0 gives no clear message of its own. The sign is a read error from the metadata drive in the operating system's log, for example a kernel I/O error for that drive. **What to do.** Stop that server and leave it stopped; the others go on as long as more than half of the servers are running. Once it is stopped, programs that created files while it led may read other files' contents through those files. In our test this still happened 60 seconds later; it ended when the program closed the file: opened again by name, it was the new, empty file. So end the programs that still have such files open, do not trust data they read through them, and write the new files again: what was written to them is not saved. Do not restart that server, not even with a new drive, and do not let it supply its metadata to another server: its metadata is not to be used again. `efs-mgmt raft-resync` does not repair it (tested on 1.0: all 242 missing entries were still missing afterwards). There is no tested way yet to rebuild such a server; it will follow here. A repair is being prepared for a later release; it prevents new damage but does not heal a server that is already damaged: that server stays stopped.

  **New in 1.0.1:** at each start a server whose store shows this damage prints, in `STORAGE/log/efsd.log`:

      kv-lsm: DIR: level 1 segments SEGMENT and SEGMENT cover one key range: reads of this store can miss rows and return deleted ones; stop this server and do not let it supply its metadata to another (K543)

  and, while the block still cannot be read, alone or beside it:

      kv-lsm: DIR: the last block of level 1 segment SEGMENT cannot be read (rc N): this server's metadata may be damaged; stop this server and do not let it supply its metadata to another (K543)

  When you upgrade, search every server's log for `(K543)` after starting the servers and **before mounting**, and treat a server
  that printed either line as above. No line does not prove a store sound.
```

## The two start lines

At `020f9cec91fe` the start was silent when the damaged segment was first by key and its block still could not be read:
`report_l1_overlaps()` took no last key from it. `d729c0b675` (branch `claude/k543-line-unread`) adds the second line for
every level 1 segment whose last block cannot be read, out of memory excepted. The entries need that commit.

The repair passed a mounted cell with the unreadable block (fcstor006, `~/orcd/scratch/efs/k543wf/081209-651bb30af1/cell.log`,
read by the tech lead): the compaction ends with rc -1, no pair, six of six creates get a fresh number.

## Source check: 1.0.1 opens a store with such a pair as before

- At `d729c0b675`, `report_l1_overlaps()` (`src/kv/kv_lsm.c`) returns nothing, changes nothing, and is called at the end of
  `manifest_load()` just before it returns success. It is the whole `src` difference from devel `ec4dee9750` (`src/kv/kv_lsm.c` only).
- The repair `651bb30af146` adds only a print to the segment open (`src/kv/kv_seg.c`); the rest of it is in the compaction.
- Run, fcstor003, `efsd` with `d729c0b675`'s `src` on copies of a real store with a pair, the read of a segment's last block
  failing with `EIO` (the cells' preload): first segment unreadable, the new line only, once per start, two starts (the build of
  `52ae5a3a4b` prints nothing there); second unreadable, both lines; both readable, the pair line only. The server was still
  running 40 s later each time.
- With `651bb30af146`'s `src` added, first segment unreadable: its `kv-seg: PATH: last block not read` line, then the new line.

## Not shown

- Searching the logs before mounting, at an upgrade, is advice from the source (the line is printed at start). Not run.
- With the repair, a server that refused a change was measured only by a small test (`put()` answers an error until the store is
  opened again). "The others go on" is from the run on devel without the repair, where the clean-up failed on another block.
- Bringing back a server that printed the first compaction line: nothing tested.
- Two or more servers printing a line: no advice, nothing tested.
