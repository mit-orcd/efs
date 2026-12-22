# G part 2 validation

Tooling branch `sol-drive/gate-part2`, commit `2b1b77376f78c5650b70dd757cd521140629617c`, based on `c48baea0ba1bd685711be97a1b611da0f7de921e`. Host source was devel `45738e44f0472d8fc22debb3dfba0de5dd0615f6` on node9901. The verified archive SHA-256 was `8bdffbb5453c6046ba9d5ee8fcbe88fe6de040acab04f881c016abca660b788a`.

The lane returned **55 PASS, 0 FAIL, 0 NOTRUN**, exit 0. All 54 fault commands matched the ordered list reconstructed from tech lead pin `4b15bde31`. That run recorded 53 PASS and one NOTRUN because the fault-linked aggregate skipped the plain-only member. On node9901 the fault-linked aggregate passed with 36 harnesses and one deliberate skip. The separate plain-tree control passed, verified by its link to the plain libefs.a and its W149 verdict. Both K274 cases ran at default rounds.

The Mac fake checks and recipe audit passed. Eight concurrent copies took at most 0.454 s on Mac and 0.121 s on node9901. The new catalogue ceiling is 1 s. Existing rows were unchanged. The dry run printed the exact ordered 54 plus one plain control without execution.

Retained on node9901:

- `/home/erbmi1/orcd/scratch/efs/gp2-708-sol-drive` contains the archive, tooling, build trees and per-command logs.
- `/data1/efs/runs/gp2-708` and `/data1/efs/mounts/gp2-708` contain the private fixture paths.
- `/data1/efs/logs/45738e44f047-sol-drive/gp2-708` contains the screen logs and rc files. Lane log SHA-256 `06a9c03b84df2c44e0bf9af9d920b6f6c28bf20dcfb94d6849cf00304d74d0da`.

No lane screen or private mount remained. The tracker hold was released and verified. G part 1 and a release verdict were outside this validation. No merge, push or manual cleanup.

Allocated bytes from screened `du -sx -B1` at inventory time:

| Retained path | Contents | Bytes |
|---|---|---:|
| `/home/erbmi1/orcd/scratch/efs/gp2-708-sol-drive` | Archive, tooling, build trees, per-command logs | 736,886,784 |
| `/data1/efs/runs/gp2-708` | Local stores and test scratch | 9,374,121,984 |
| `/data1/efs/mounts/gp2-708` | Private mount directories after teardown | 139,264 |
| `/data1/efs/logs/45738e44f047-sol-drive/gp2-708` | Screen logs, exit codes and timing evidence | 134,262,784 |
