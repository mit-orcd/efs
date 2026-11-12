# K119: a failed snapshot import ends in a state the member can leave (Task GE)

- [K119: a failed snapshot import ends in a state the member can leave (Task GE)](../k119-failed-import-clears-20261111.md): **round 5** (Nov 12, branch `claude/task-ge-k119-977417`, unmerged): the mark load never deletes a mark, every import writes and syncs the mark before its first batch even when dirty, an absent mark at settle counts as cleared, the load requests the resync for the runtime attach callers; the equal-index limitation has a fourth route; no live run
