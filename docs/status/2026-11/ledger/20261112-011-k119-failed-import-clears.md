# K119: a failed snapshot import ends in a state the member can leave (Task GE)

- [K119: a failed snapshot import ends in a state the member can leave (Task GE)](../k119-failed-import-clears-20261111.md): **round 3** (Nov 12, branch `claude/task-ge-k119-977417`, unmerged): the Raft core syncs the snapshot record before an install returns, a stale settle cannot clear the mark, an unreadable mark is dirty; known limitation: a dirty member at the image own index is not repaired by that image; no live run
