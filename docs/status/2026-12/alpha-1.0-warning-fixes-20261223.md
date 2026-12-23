# The defects the 1.0 warning names, and their fixes (Dec 23)

The warning text for the release page v1.0.0-alpha is not published (D190); the defects are to be fixed. Which row fixes which point,
and what each still lacks. State of devel f25fe1cf6.

| Point of the warning | Rows | State | Lacks |
|---|---|---|---|
| Small in-place writes: zeros over old bytes | [K474](../k/K474.md) | on devel since af525ec9b | nothing |
| read() ends with EIO after 8 s beside a busy writer | [K473](../k/K473.md) | first fix withdrawn, it made K485 worse | K485's fix, then rebuilt on it |
| Connection limit: fsync() and close() return EIO | [K387](../k/K387.md), [K480](../k/K480.md), [K502](../k/K502.md) | K387 built; cause of the last EIO found; K480 has red units | K387: the watcher must not hold the only connection, then its lists; K480 and the first half of K502 after it |
| read() returns older data than a finished write() | [K485](../k/K485.md), [K482](../k/K482.md), [K262](../k/K262.md) | first cause: fix built; second cause: design accepted | first cause rebased on K474 and K500, then lists; second cause: units and code |
| First server started without its drive: EIO on healthy mounts | [K497](../k/K497.md), [K498](../k/K498.md), [K475](../k/K475.md) | K497 complete; the part of K498 that let such a server vote is on devel | K497 lands behind K501; `--init-cluster`: five points and the way back of a lost server; K475: status line |
| Two mounts on one 128 KiB part: a finished write lost | [K500](../k/K500.md), [K501](../k/K501.md) | K500: one more change, in the counter that gives a write up ([K514](../k/K514.md)); K501: form accepted, with a condition for [K508](../k/K508.md) | K500: red unit and change, then the lists again; the ten pairs run; K501: units, then code, same session |
| An old server deletes a new cluster's data | [K398](../k/K398.md) | red tests; the older fix branch needs its rebase | rebase, the open cases green, full lists |

The order and what is still in scope since the freeze: [page](alpha-1.0.1-freeze-20261223.md) (D198). Before it:
K474, K500, K508, K501, K485's first cause, K497, K485's second cause, K473, K387. K398, K475 and `--init-cluster` change
the server and go beside it. [K508](../k/K508.md) (zeros over another mount's bytes
after a given-up write) is not in the warning; since Dec 23 it is shown on plain builds, 1.0 included, and the user decided that 1.0.1 fixes it (D196).

## The release: an early 1.0.1 (D191)

Decided by the user on Dec 23. Recommended by the coordinator and by fable with it: 1.0.1 opens a cluster made by 1.0.
The version numbers defined in the source (protocol 26, usage and node files 2) are the same on d6c2a095ec2a and on devel c922ef1b6;
a cluster made and stopped in order
by 1.0 was opened by devel (5d9f52c40) in one run on fcstor003, TCP, three members on one host: 20,100 files, 2.59 GB, contents and
attributes equal, new writes, deletes and a restart correct; a 1.0 client on devel's servers read the same. Servers of different builds
refuse each other by their build id, in 1.0 too, so all servers and mounts are stopped for the change. Still to come: a take-over after
kill -9, a half-received metadata image on disk (its format changed with [K352](../k/K352.md)), and the rest of the source comparison. C1b, [D173's](../decisions.md) standalone start and [K506](../k/K506.md) would each
refuse a 1.0 store, so they would land after 1.0.1 is cut.
