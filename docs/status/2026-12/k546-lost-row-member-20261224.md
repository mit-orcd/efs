# K546: what a member does when it is shown to have lost a row (forms and a pick, Dec 24 2026)

No code. By source only, nothing run: `claude/102-server-join` `bbac1de364` (K546 joined with K507 and K545). Row:
[K546](../k/K546.md). The built K546 keeps the file and prints one line; the member goes on serving.

**In POSIX terms, today:** if the member that lost the row leads, `stat()` and `open()` of a live file return `ENOENT`.

## What is known at that moment

`host_inode_rows_ask`, after this member's ReadIndex and each voter's own:

- the group, and up to 1,024 inode numbers this store finds dead (row absent, version above 0, no pending intent);
- for each other voter: no answer, or per inode present, absent or unknown. Numbers are never given out again, so
  "present" at that later read means the row existed at this member's read.
- **Not known:** the row's content (one state byte per row), why it is missing, and which directory entries, chunk rows,
  other keys or never-asked inodes are also wrong. The log counts rows per voter and names no inode.

**One "present" does not say which store is wrong**: a damaged store can also show a removed file again
([K507](../k/K507.md)). With three voters, this member saying absent:

| the other two | what it shows |
|---|---|
| present, present | this member lost the row |
| present, absent | more likely the one that has it holds a removed row |
| present, no answer | nothing |

So either form may act only on the first line. The code now keeps one yes/no per inode; it needs a count per inode (local).
For a segment, `host_pack_object_remote` stops at the first voter that has the object and would have to ask the other.

It is found only when something asks: the rebuild walk after a lost reclaim journal, the undecided list, recovery, and
a pack object lookup. Client reads never ask.

## At which applied index the answers are compared

**At none: 253 carries no index** (`rc`, `group`, `count`, one byte per row; 251/252 and the pack reply carry none either).
It needs none, so **no new field**: an index could not be used, because this member cannot read its store at a past one.
The order of the reads does the work:

1. This member takes its ReadIndex, then reads its row.
2. It sends the query. Each voter takes **its own** ReadIndex after the request arrives: a leader starts a round begun
   after the arrival, a follower never joins a round already sent (`read_proof.c`), and both wait until applied.
3. So every row a voter reads is at an index no older than anything this member had applied when it read. Each row
   may be read at a different, later index; that does not matter, since a number is never given out again.

| case | why it cannot read as a loss |
|---|---|
| a voter is behind | it waits for its ReadIndex; without one it answers no row (no answer) |
| row removed a moment ago | removed before this member's read: the voter says absent. Removed after it: this member saw the row, or had already lost it |
| row created a moment ago | the number was collected (a fragment file, a listed entry) before the ReadIndex, so the create is covered |
| **an answer that crossed an apply** | **open in the built code.** This member and a voter read the row, then ask for an intent. A RESOLVE applying between the two reads as "absent, no intent" |

**Rule for the last line:** each local read, on both ends, asks for the intent **before** the row (or reads both from
one pinned view, `efs_kv_lsm_view_pin`). One RESOLVE is one atomic batch (`include/efs/kv.h`; that a concurrent reader
sees it at once was not checked). Before halting, take a fresh ReadIndex and read again: a row there now is not a loss.
Local change, no wire. A voter's **present** is one read of one key and needs no such care; it is the only answer that
counts towards a loss. The same window is in the built deletion rule (a false "absent" counts towards dead) and should
be closed before K546 lands; whether a create can answer before its RESOLVE is applied was not traced.

## Form A: halt, as K507 does for a damaged block

- `host_store_damaged` on the group. K545's `host_store_failed` is member-wide, so **both** groups' reads and reclaim
  verdicts stop here; calling it a halt of one group would be wrong. By the K545 page, a failed store does
  not by itself make the member's other group give up the lead, so both groups should be marked.
- **Caller, two other members healthy:** no errno; this member answers `NOT_PRIMARY` with a hint, a group it led elects
  (calls wait for that).
- **Caller, a second member also out:** no quorum; metadata calls wait and return -1 `EIO` after 30 s (reads up to 60 s).
- If the rebuild walk was running, its marker stays and this member refuses new data PUTs while halted. What `write()`
  and `fsync()` then return with 2+1 placement: not traced.
- **Wire: none.**
- Needs: (1) a **durable mark**: `damaged_row` is in memory, a restart clears it, and unlike a bad block a missing row is
  not tripped over again until a walk asks. Kept inside `mdraft/kv`, so K548's rebuild, which puts a new directory
  there, leaves it behind (not checked that the engine tolerates the extra file). (2) its own reason and line: today's
  halt says "unreadable block". It should name the inodes.
- **Way back, K548's order** (design on `claude/k548-resync-replace` `8146cb7b7d`, **not built**):
  1. stop the member; the other two stay up, with sound stores;
  2. `efsd --rebuild-kv STORAGE [ROOT...]`: keeps identity, vote, log and fragments, starts a new `mdraft/kv` with both
     groups' import marks, renames the old one to `mdraft/kv.damaged`;
  3. start the member; it asks each leader for an image and imports it into the empty store;
  4. remove `mdraft/kv.damaged` by hand (the server never does).

  Today nothing keeps the member: `raft-resync` writes through the damaged store, an emptied store is not taken back
  (remove it and join a new node), and moving only `mdraft/kv` aside is unsafe (the log before the applied index is
  skipped). So **A lands with or after K548**, as fable ruled for K549.

## Form B: repair the row from the majority

- **Caller:** no errno, the member stays in service.
- **Wire: a change** for inodes (a reply or message that carries row bytes; new protocol number). Segments: the existing
  `PACK_OBJECT_READ` already returns the object, so none.
- The write cannot be a plain local put: an unlink applied between the peer's read and the put would bring the file
  back. It has to be ordered with apply (a log entry, or apply held across read and put).
- It restores only the rows asked about. Directory entries, chunk rows, version keys and every other inode stay unknown,
  and the store that lost them keeps serving, and may lead.

## Pick: A

A store shown to have lost one row cannot be trusted for the rows nobody asked about. Repair fixes the evidence and
leaves the defect serving. Halt on **present on every other voter** only; in the other two lines keep the file as today
and log the member and the inodes. A costs one spare copy until the member is rebuilt (K548).

Red units it would owe: a RESOLVE applied between the two reads is not "absent"; both others present halts and survives a restart; one present with one absent, and one present
with one silent, do not halt; a voter count of one keeps today's rule.
