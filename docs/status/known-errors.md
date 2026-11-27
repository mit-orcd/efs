# Known errors of alpha 1.0: rare defects, parked

A row is parked here by the user's decision [D67](decisions.md) (Nov 27 2026) when it is among the hardest to reproduce. The coordinator's reading of that, as a rule:

1. No reproducer fails on demand: the defect was seen a few times in thousands of operations, or only in a tight race between two clients on the same file.
2. Nothing wrong stays stored: the data on the members is correct, and the application can repeat the call.

A parked row stays OPEN in the [K register](alpha-1.0-2plus1-checklist.md) with "Blocks alpha: no" and the word PARKED in its disposition. It is listed in the release notes of alpha 1.0 as a known error. It leaves this page when it is fixed, or when it is seen again at a rate that breaks rule 1; then it blocks again. A defect that can be reproduced on demand, that returns an error to one client on a healthy cluster in ordinary use, or that leaves wrong data stored is never parked.

Each entry says, as a storage engineer would: the system call, the condition, what the call returns, what POSIX or a local file system returns, and how often it was seen.

## Parked

| Row | System call and condition | What the application gets | What POSIX expects | Seen | Stored data |
| --- | --- | --- | --- | --- | --- |
| [K186](k/K186.md) | One `read()` of more than 512 KiB by client B while client A truncates or rewrites the same file | Old bytes with a short count that ends at a multiple of 512 KiB; on a rewrite old bytes followed by new ones | The file as it was before or after the truncate (D66); a local Linux file system can cut such a read short as well | 2 of 40,532 reads in a 150 s two-client race (nuc, Nov 27); never on demand | Correct; the next read is right |
| [K184](k/K184.md) | `open()` with `O_CREAT` while other processes create, unlink and stat in the same directory, healthy cluster | `EIO` | Success, or a true answer such as `EEXIST` | 1 of 2,080 creates in one stress run (nuc, Nov 27); not reproduced | Not traced whether the file exists after the failed call; a repeated `open()` with `O_CREAT` is safe |

## Candidates, not parked

These are open and still block alpha. They are named here because their evidence is thin, so the next result decides between fixed, parked and blocking.

| Row | Why it is a candidate | What decides |
| --- | --- | --- |
| [K170](k/K170.md): `write()` returns `ENOMEM` when the client's write cache is full | The fix is on devel. The original workload failed 2 of 2 on one host and 1 of 12 on another, so the proof that the fix works is hard to obtain | The 48-pair run on node9900 (in progress Nov 27): no `ENOMEM` on devel and at least 3 on the old build moves the row to VERIFY; too few failures on the old build makes it a parking candidate |
| [K106](k/K106.md): `fsync()` or `close()` returns `EIO` while one of three members hangs | The main case is fixed. What is left (the member hangs late in the commit step) was read from the code and has not been seen since the fix; the 30-run series on the fix was never run | That series: 0 failures of 30 moves the row to VERIFY with the leftover parked here |
