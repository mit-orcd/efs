# Wave 351: three unmerged attempts kept as bundles

[Register](../../alpha-1.0-2plus1-checklist.md): **Dec 9**. Three branches whose commits are cited by evidence pages but were not merged are kept as Git bundles outside Git, and the branches are deleted (no-backlog rule). Restore with `git fetch <bundle> <branch>:<branch>`; each bundle holds only the commits not in devel `e1d21db33`.

| Branch | Head | Bundle | sha256 | Cited by |
|---|---|---|---|---|
| `claude/k260-open-before-send` | `17003b6ce` | `/Users/mike/efs-artifacts/bundles/k260-open-before-send-17003b6ce.bundle` | `d94502f739ea711dfbfb4f9d1ebc67e8733fd0f631b56968ffcac72c2cf24d3d` | [K260 lent slot](../../2026-12/k260-lent-slot-20261208.md) |
| `claude/k261-one-proof` | `7f8939433` | `/Users/mike/efs-artifacts/bundles/k261-one-proof-7f8939433.bundle` | `db68fb953a7652684a77f3e07f6bd5842f3c81d0c079dc404a973b98007d18da` | [K261 one proof](../../2026-12/k261-one-proof-20261207.md), [K261](../../k/K261.md) |
| `claude/k274-skip-flush-read-13d76c` | `e399b021e` | `/Users/mike/efs-artifacts/bundles/k274-skip-flush-read-13d76c-e399b021e.bundle` | `e64f2f4871a95da88eb2403ef75f550c14dc2e486ec7bf07457a7f15a93b46df` | [K274 old chunk read](../../2026-12/k274-old-chunk-read-20261208.md) |
