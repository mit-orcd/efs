# Glossary

Project words used on the status pages, one line each.

| Word | Meaning |
| --- | --- |
| K row | One recorded defect, limit or piece of work, numbered K1, K2 and so on. Its page is `docs/status/k/K<NNN>.md`. |
| State | The state of a K row: OPEN, VERIFY, DECIDED, FIXED, VERIFIED or CLOSED. |
| OPEN | The row is not resolved. |
| VERIFY | A repair is in, and a check of it is still owed. |
| DECIDED | A decision settles the row, for example that it is not in the alpha. |
| FIXED | The repair is in. |
| VERIFIED | The repair is in and checked. |
| CLOSED | The row is closed without a repair, for example because nothing was found to repair. |
| Closed state | FIXED, VERIFIED or CLOSED. The generated indexes count the other states as not closed. |
| Kind | The line of a row page that says which part of the system the row is about. |
| Track | The line of a row page that names the release or package the row is placed in, if one is named. |
| Blocks alpha | The line of a row page that says whether the row blocks the alpha. |
| D decision | A decision of Mike's, numbered D1, D2 and so on, recorded in [decisions.md](decisions.md). |
| Release | A tagged version, such as alpha 1.0.3. |
| Package | Work on a branch, numbered like a release, such as 1.0.8. Which release its rows end in is decided later. |
| Alpha | The pre-release series of EFS. |
| Wave | A numbered round of work in the dated pages and the ledger. The number is not a release. |
| Gate | A named check that a release or a change must pass, such as a POSIX suite run. |
| Cell | One measured case of a test or benchmark, for example one call with one number of threads over one transport. |
| Member | One server of a cluster, holding its share of the data and metadata. |
| Mount | One running client, mounted at a directory, that programs use with POSIX calls. |
| Server | One `efsd` process of the cluster. |
| Leader | The member that orders the changes of a metadata group. |
| Metadata group | A part of the metadata that is kept and agreed on together. |
| Lane | A part of the metadata or data path that is handled on its own; the word is used in older design pages. |
| Publication | The step that makes written data visible and recorded in the metadata. |
| Fragment | One piece of a file's data or parity stored on a member. |
| 2+1 | Two data fragments and one parity fragment. |
| Raft | The protocol the servers use to agree on metadata changes. |
| Level 2 | A level of the metadata store's files on disk, named in log lines about the store. |
| Hold | A reservation of a host or a test pause, recorded by the host tracker; also a pause a test puts into the code. |
| Fence, shut out | An operator's step that stops a mount's session on the servers. |
| Known error | A rare defect that is parked: hard to reproduce, and it leaves no wrong data stored ([known errors](known-errors.md)). |
| Parked | Listed as a known error and not blocking the alpha. |
| 5 % rule | A speed change is kept only if it saves at least 5 % of the call. |
| NOTRUN | The check or run did not happen. |
| PASS, FAIL | The check passed or failed. |
| devel | The main development branch. |
| POSIX | The standard interface of calls such as `open()`, `read()`, `write()`, `stat()` and `rename()`. |
| TCP, RDMA | The two transports between mounts and servers. |
| FUSE | The Linux interface through which the mount serves file system calls. |
