# K119: a failed snapshot import ends in a state the member can leave (Task GE)

- [K119: a failed snapshot import ends in a state the member can leave (Task GE)](../k119-failed-import-clears-20261111.md): **fix, durable import mark and unit tests committed on a task branch, lanes pass on nuc; a failure before any store write is cleared without a resync, a failure after the mark keeps applies off across a restart; no live run** (Nov 12, branch `claude/task-ge-k119-977417`)
