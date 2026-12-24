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
  not tripped over again until a walk asks; a file inside the KV directory, so a resync with an empty directory removes
  it. (2) its own reason and line: today's halt says "unreadable block". It should name the inodes.
- **Way back:** bring the member in again with an empty store directory ([K548](../k/K548.md): a merge onto the old
  store keeps what it wrongly shows). Those steps are on `claude/k543-resync`, not merged; `efsd --rebuild-kv` does not
  exist. I did not run or check them. **If they do not hold, 1.0.2 has no way back** and the cluster runs on two of
  three until one exists.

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
and log the member and the inodes. A costs one spare copy until the member is resynced, so it should not land before
the resync steps are verified (K548).

Red units it would owe: both others present halts and survives a restart; one present with one absent, and one present
with one silent, do not halt; a voter count of one keeps today's rule.
