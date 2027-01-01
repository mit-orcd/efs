# M1 · Cost of 16 operations

**Writing a new file had four exchanges near 3 ms, writing with fsync had five, and appending with fsync had five. None of the other 13 operations had a request position with a median of 2–4 ms. All operations gained throughput at 24 threads, but the smallest gains were Rename across (1.04×), Read 4 KiB (3.76×), and Rmdir (6.28×).**

## 1 · Calls through one mount

| Operation | Calls/s, 1 thread | Median ms, 1 thread | Calls/s, 24 threads | Median ms, 24 threads | 99th percentile ms, 24 threads |
| --- | --- | --- | --- | --- | --- |
| Stat | 2,857.44 | 0.344 | 38,352.34 | 0.578 | 1.260 |
| Open + close | 377.70 | 2.614 | 3,200.33 | 5.184 | 28.738 |
| Read 4 KiB | 333.08 | 2.882 | 1,251.01 | 15.005 | 70.767 |
| Write 4 KiB | 75.79 | 13.349 | 875.52 | 26.403 | 41.753 |
| Write 4 KiB + fsync | 61.44 | 16.107 | 612.22 | 37.146 | 66.573 |
| Append 4 KiB + fsync | 48.33 | 15.795 | 334.00 | 69.234 | 107.696 |
| Mkdir | 457.91 | 1.817 | 4,391.75 | 4.573 | 15.012 |
| Rmdir | 570.82 | 1.583 | 3,585.68 | 5.504 | 22.049 |
| Rename within | 139.32 | 6.560 | 1,605.20 | 14.445 | 24.760 |
| Rename across | 120.02 | 8.092 | 125.13 | 188.208 | 246.033 |
| Unlink | 118.88 | 7.968 | 1,103.80 | 20.260 | 53.091 |
| Chmod | 212.67 | 4.695 | 1,935.64 | 12.125 | 17.367 |
| Truncate to zero | 190.14 | 4.823 | 1,821.19 | 12.936 | 18.358 |
| Symlink + readlink | 522.74 | 1.872 | 4,813.03 | 4.885 | 7.497 |
| Hard link | 137.93 | 6.989 | 1,351.08 | 17.210 | 32.482 |
| List 2,000 names | 302.67 | 3.349 | 1,981.04 | 11.048 | 17.390 |

Tracker samples showed E0 shared cluster holds on both hosts. They identify shared use without measuring the other workloads. A call includes every step named in the operation, through close where applicable. Each listing traversed 2,000 names. Rates include time waiting for the last worker to finish. Cross-directory rename rose only 4.26% and its median went from 8.09 to 188.21 ms.

## 2 · Requests to members, one thread

| Operation | Kernel request | Request type sent | Member | Requests per call | Median, ms |
| --- | --- | --- | --- | --- | --- |
| Stat | LOOKUP | INODE_LOOKUP | 1 | 2.00000 | 0.100 |
| Stat | GETATTR | INODE_GETATTR | 1 | 1.00000 | 0.089 |
| Open + close | LOOKUP | INODE_LOOKUP | 1 | 2.00000 | 0.109 |
| Open + close | OPEN | INODE_GETATTR | 1 | 1.00000 | 0.093 |
| Open + close | OPEN | INODE_GETCHUNKS | 1 | 1.00000 | 0.098 |
| Open + close | OPEN | SESSION / GET | 1 | 0.00010 | 0.126 |
| Open + close | OPEN | SESSION / REGISTER_ESTABLISH | 1 | 0.00010 | 0.862 |
| Open + close | OPEN | SESSION / LEASE_EDGE_DEFERRED / OPEN | 1 | 1.00000 | 1.995 |
| Open + close | OPEN | RAFT_MKFS / DELEGATION | 1 | 1.00000 | 0.098 |
| Open + close | RELEASE | RAFT_MKFS / DELEGATION | 1 | 1.00000 | 0.093 |
| Open + close | RELEASE | SESSION / LEASE_EDGE_DEFERRED / CLOSE | 1 | 1.00000 | 1.352 |
| Read 4 KiB | LOOKUP | INODE_LOOKUP | 1 | 2.00000 | 0.114 |
| Read 4 KiB | OPEN | INODE_GETATTR | 1 | 1.00000 | 0.096 |
| Read 4 KiB | OPEN | INODE_GETCHUNKS | 1 | 1.00000 | 0.098 |
| Read 4 KiB | OPEN | SESSION / LEASE_EDGE_DEFERRED / OPEN | 1 | 1.00000 | 1.901 |
| Read 4 KiB | OPEN | RAFT_MKFS / DELEGATION | 1 | 1.00000 | 0.098 |
| Read 4 KiB | READ | INODE_GETATTR | 1 | 1.00000 | 0.094 |
| Read 4 KiB | READ | INODE_GETCHUNKS | 1 | 1.00000 | 0.099 |
| Read 4 KiB | RELEASE | RAFT_MKFS / DELEGATION | 1 | 1.00000 | 0.092 |
| Read 4 KiB | RELEASE | SESSION / LEASE_EDGE_DEFERRED / CLOSE | 1 | 1.00000 | 1.383 |
| Read 4 KiB | NOTRUN — worker lacks FUSE ID | INODE_GETATTR | 1 | 1.00000 | 0.092 |
| Read 4 KiB | NOTRUN — worker lacks FUSE ID | GET_CHUNK | 2 | 0.01400 | 0.373 |
| Read 4 KiB | NOTRUN — worker lacks FUSE ID | GET_CHUNK | 3 | 0.01280 | 0.380 |
| Read 4 KiB | NOTRUN — worker lacks FUSE ID | GET_CHUNK | 1 | 0.01320 | 0.425 |
| Read 4 KiB | NOTRUN — worker lacks FUSE ID | GET_SEGMENT | 1 | 0.01190 | 0.394 |
| Read 4 KiB | NOTRUN — worker lacks FUSE ID | GET_SEGMENT | 2 | 0.01040 | 0.359 |
| Read 4 KiB | NOTRUN — worker lacks FUSE ID | GET_SEGMENT | 3 | 0.00730 | 0.312 |
| Write 4 KiB | LOOKUP | INODE_LOOKUP | 1 | 2.00000 | 0.111 |
| Write 4 KiB | CREATE | INODE_GETATTR | 1 | 1.00000 | 0.089 |
| Write 4 KiB | CREATE | CREATE_RETAINED / probe | 1 | 1.00000 | 0.101 |
| Write 4 KiB | CREATE | SESSION / GET | 1 | 0.00010 | 0.094 |
| Write 4 KiB | CREATE | SESSION / REGISTER_ESTABLISH | 1 | 0.00010 | 0.755 |
| Write 4 KiB | CREATE | CREATE_RETAINED / submit | 1 | 1.00000 | 2.005 |
| Write 4 KiB | CREATE | SESSION / LEASE_EDGE_DEFERRED / OPEN + CLEAR_PENDING | 1 | 1.00000 | 1.549 |
| Write 4 KiB | WRITE | SESSION / GET | 1 | 0.00050 | 0.106 |
| Write 4 KiB | RELEASE | RAFT_MKFS / DELEGATION | 1 | 2.00000 | 1.814 |
| Write 4 KiB | RELEASE | SESSION / DELEGATE / SURRENDER | 1 | 1.00000 | 2.357 |
| Write 4 KiB | FLUSH | INODE_GETCHUNKS | 1 | 0.99990 | 0.107 |
| Write 4 KiB | RELEASE | SESSION / LEASE_EDGE_DEFERRED / CLOSE | 1 | 1.00000 | 2.611 |
| Write 4 KiB | FLUSH | RAFT_MKFS / DELEGATION | 1 | 0.99990 | 4.497 |
| Write 4 KiB | FLUSH | RAFT_MKFS / PUT_TICKET_ADMIT | 1 | 0.99990 | 2.299 |
| Write 4 KiB | FLUSH | PUT_CHUNK | 1 | 0.99990 | 0.617 |
| Write 4 KiB | FLUSH | PUT_CHUNK | 2 | 0.99990 | 0.547 |
| Write 4 KiB | FLUSH | PUT_CHUNK | 3 | 0.99990 | 0.537 |
| Write 4 KiB | FLUSH | REPORT_CHUNKS | 1 | 0.99990 | 1.189 |
| Write 4 KiB | NOTRUN — worker lacks FUSE ID | INODE_GETCHUNKS | 1 | 0.00010 | 0.122 |
| Write 4 KiB | NOTRUN — worker lacks FUSE ID | RAFT_MKFS / DELEGATION | 1 | 1.00010 | 4.776 |
| Write 4 KiB | NOTRUN — worker lacks FUSE ID | RAFT_MKFS / PUT_TICKET_ADMIT | 1 | 0.00010 | 1.566 |
| Write 4 KiB | NOTRUN — worker lacks FUSE ID | PUT_CHUNK | 3 | 0.00010 | 0.892 |
| Write 4 KiB | NOTRUN — worker lacks FUSE ID | PUT_CHUNK | 2 | 0.00010 | 0.927 |
| Write 4 KiB | NOTRUN — worker lacks FUSE ID | PUT_CHUNK | 1 | 0.00010 | 1.863 |
| Write 4 KiB | NOTRUN — worker lacks FUSE ID | REPORT_CHUNKS | 1 | 0.82140 | 0.065 |
| Write 4 KiB | NOTRUN — worker lacks FUSE ID | RAFT_MKFS / PUT_TICKET_SETTLE | 1 | 1.00000 | 1.452 |
| Write 4 KiB + fsync | LOOKUP | INODE_LOOKUP | 1 | 2.00000 | 0.117 |
| Write 4 KiB + fsync | CREATE | INODE_GETATTR | 1 | 1.00000 | 0.093 |
| Write 4 KiB + fsync | CREATE | CREATE_RETAINED / probe | 1 | 1.00000 | 0.102 |
| Write 4 KiB + fsync | CREATE | CREATE_RETAINED / submit | 1 | 1.00000 | 1.561 |
| Write 4 KiB + fsync | CREATE | SESSION / LEASE_EDGE_DEFERRED / OPEN + CLEAR_PENDING | 1 | 1.00000 | 2.305 |
| Write 4 KiB + fsync | FSYNC | INODE_GETCHUNKS | 1 | 1.00000 | 0.119 |
| Write 4 KiB + fsync | FSYNC | RAFT_MKFS / DELEGATION | 1 | 1.00000 | 4.654 |
| Write 4 KiB + fsync | FSYNC | RAFT_MKFS / PUT_TICKET_ADMIT | 1 | 1.00000 | 1.554 |
| Write 4 KiB + fsync | FSYNC | PUT_CHUNK | 1 | 1.00000 | 0.658 |
| Write 4 KiB + fsync | FSYNC | PUT_CHUNK | 2 | 1.00000 | 0.642 |
| Write 4 KiB + fsync | FSYNC | PUT_CHUNK | 3 | 1.00000 | 0.647 |
| Write 4 KiB + fsync | FSYNC | REPORT_CHUNKS | 1 | 1.00000 | 1.186 |
| Write 4 KiB + fsync | RELEASE | RAFT_MKFS / DELEGATION | 1 | 2.00000 | 1.944 |
| Write 4 KiB + fsync | RELEASE | SESSION / DELEGATE / SURRENDER | 1 | 1.00000 | 1.030 |
| Write 4 KiB + fsync | RELEASE | SESSION / LEASE_EDGE_DEFERRED / CLOSE | 1 | 1.00000 | 2.708 |
| Write 4 KiB + fsync | WRITE | SESSION / GET | 1 | 0.00060 | 0.112 |
| Write 4 KiB + fsync | NOTRUN — worker lacks FUSE ID | RAFT_MKFS / DELEGATION | 1 | 1.00000 | 4.903 |
| Write 4 KiB + fsync | NOTRUN — worker lacks FUSE ID | RAFT_MKFS / PUT_TICKET_SETTLE | 1 | 1.00000 | 1.527 |
| Write 4 KiB + fsync | FSYNC · worker | DATA_COMMIT | 3 | 1.00000 | 2.955 |
| Write 4 KiB + fsync | FSYNC · worker | DATA_COMMIT | 2 | 1.00000 | 2.961 |
| Write 4 KiB + fsync | FSYNC · worker | DATA_COMMIT | 1 | 1.00000 | 2.973 |
| Write 4 KiB + fsync | NOTRUN — worker lacks FUSE ID | REPORT_CHUNKS | 1 | 0.14160 | 0.067 |
| Append 4 KiB + fsync | LOOKUP | INODE_LOOKUP | 1 | 2.00000 | 0.132 |
| Append 4 KiB + fsync | OPEN | INODE_GETATTR | 1 | 1.00000 | 0.103 |
| Append 4 KiB + fsync | OPEN | SESSION / LEASE_EDGE_DEFERRED / OPEN | 1 | 1.00000 | 1.753 |
| Append 4 KiB + fsync | OPEN | RAFT_MKFS / DELEGATION | 1 | 1.00000 | 0.100 |
| Append 4 KiB + fsync | WRITE | INODE_APPEND | 1 | 1.00000 | 1.797 |
| Append 4 KiB + fsync | WRITE | INODE_GETCHUNKS | 1 | 1.00000 | 0.114 |
| Append 4 KiB + fsync | WRITE | GET_SEGMENT | 1 | 0.06200 | 0.388 |
| Append 4 KiB + fsync | WRITE | GET_SEGMENT | 2 | 0.05680 | 0.371 |
| Append 4 KiB + fsync | WRITE | RAFT_MKFS / PUT_TICKET_ADMIT | 1 | 1.00000 | 1.211 |
| Append 4 KiB + fsync | WRITE | PUT_CHUNK | 1 | 1.00000 | 0.541 |
| Append 4 KiB + fsync | WRITE | PUT_CHUNK | 2 | 1.00000 | 0.524 |
| Append 4 KiB + fsync | WRITE | PUT_CHUNK | 3 | 1.00000 | 0.532 |
| Append 4 KiB + fsync | WRITE | REPORT_CHUNKS | 1 | 1.00000 | 2.627 |
| Append 4 KiB + fsync | RELEASE | RAFT_MKFS / DELEGATION | 1 | 1.00000 | 0.108 |
| Append 4 KiB + fsync | RELEASE | SESSION / LEASE_EDGE_DEFERRED / CLOSE | 1 | 1.00000 | 1.185 |
| Append 4 KiB + fsync | WRITE | GET_SEGMENT | 3 | 0.04120 | 0.356 |
| Append 4 KiB + fsync | WRITE | GET_CHUNK | 2 | 1.27920 | 0.330 |
| Append 4 KiB + fsync | WRITE | GET_CHUNK | 3 | 1.25840 | 0.335 |
| Append 4 KiB + fsync | WRITE | GET_CHUNK | 1 | 1.22240 | 0.333 |
| Append 4 KiB + fsync | WRITE | SESSION / GET | 1 | 0.00010 | 0.108 |
| Append 4 KiB + fsync | WRITE | SESSION / REGISTER | 1 | 0.00010 | 1.192 |
| Append 4 KiB + fsync | WRITE | SESSION / ESTABLISH | 1 | 0.00010 | 1.709 |
| Append 4 KiB + fsync | WRITE | CLIENT_HELLO | 2 | 0.00010 | 0.129 |
| Append 4 KiB + fsync | NOTRUN — worker lacks FUSE ID | RAFT_MKFS / PUT_TICKET_SETTLE | 1 | 1.00000 | 2.107 |
| Append 4 KiB + fsync | FSYNC · worker | DATA_COMMIT | 3 | 1.00000 | 3.187 |
| Append 4 KiB + fsync | FSYNC · worker | DATA_COMMIT | 2 | 1.00000 | 3.205 |
| Append 4 KiB + fsync | FSYNC · worker | DATA_COMMIT | 1 | 1.00000 | 3.218 |
| Mkdir | LOOKUP | INODE_LOOKUP | 1 | 2.00000 | 0.112 |
| Mkdir | MKDIR | INODE_GETATTR | 1 | 1.00000 | 0.095 |
| Mkdir | MKDIR | INODE_CREATE | 1 | 1.00000 | 1.357 |
| Rmdir | LOOKUP | INODE_LOOKUP | 1 | 2.00000 | 0.103 |
| Rmdir | RMDIR | INODE_GETATTR | 1 | 1.00000 | 0.089 |
| Rmdir | RMDIR | INODE_LOOKUP | 1 | 0.57030 | 0.091 |
| Rmdir | RMDIR | INODE_UNLINK | 1 | 1.00000 | 1.163 |
| Rename within | LOOKUP | INODE_LOOKUP | 1 | 4.00000 | 0.111 |
| Rename within | RENAME | INODE_GETATTR | 1 | 3.00000 | 0.094 |
| Rename within | RENAME | INODE_LOOKUP | 1 | 2.00000 | 0.097 |
| Rename within | RENAME | INODE_RENAME_AT | 1 | 1.00000 | 5.345 |
| Rename across | LOOKUP | INODE_LOOKUP | 1 | 4.00000 | 0.106 |
| Rename across | RENAME | INODE_GETATTR | 1 | 4.00000 | 0.094 |
| Rename across | RENAME | INODE_LOOKUP | 1 | 2.00000 | 0.098 |
| Rename across | RENAME | INODE_RENAME_AT | 1 | 1.00000 | 6.701 |
| Unlink | LOOKUP | INODE_LOOKUP | 1 | 2.00000 | 0.132 |
| Unlink | UNLINK | INODE_GETATTR | 1 | 1.00000 | 0.092 |
| Unlink | UNLINK | INODE_LOOKUP | 1 | 1.00000 | 0.119 |
| Unlink | UNLINK | INODE_UNLINK | 1 | 1.00000 | 7.231 |
| Chmod | LOOKUP | INODE_LOOKUP | 1 | 2.00000 | 0.108 |
| Chmod | SETATTR | INODE_GETATTR | 1 | 3.00000 | 0.091 |
| Chmod | SETATTR | RAFT_MKFS / DELEGATION | 1 | 3.00000 | 0.088 |
| Chmod | SETATTR | SESSION / DELEGATE / BARRIER_BEGIN | 1 | 1.00000 | 1.246 |
| Chmod | SETATTR | INODE_SETATTR | 1 | 1.00000 | 0.996 |
| Chmod | SETATTR | SESSION / DELEGATE / BARRIER_CANCEL | 1 | 1.00000 | 1.563 |
| Truncate to zero | LOOKUP | INODE_LOOKUP | 1 | 2.00000 | 0.117 |
| Truncate to zero | SETATTR | INODE_GETATTR | 1 | 4.00000 | 0.093 |
| Truncate to zero | SETATTR | RAFT_MKFS / DELEGATION | 1 | 3.00000 | 0.092 |
| Truncate to zero | SETATTR | SESSION / DELEGATE / BARRIER_BEGIN | 1 | 1.00000 | 1.241 |
| Truncate to zero | SETATTR | INODE_SETATTR | 1 | 1.00000 | 1.062 |
| Truncate to zero | SETATTR | SESSION / DELEGATE / BARRIER_CANCEL | 1 | 1.00000 | 1.504 |
| Symlink + readlink | LOOKUP | INODE_LOOKUP | 1 | 4.00000 | 0.106 |
| Symlink + readlink | SYMLINK | INODE_GETATTR | 1 | 2.00000 | 0.094 |
| Symlink + readlink | SYMLINK | INODE_CREATE | 1 | 1.00000 | 0.996 |
| Symlink + readlink | READLINK | INODE_READLINK | 1 | 1.00000 | 0.111 |
| Hard link | LOOKUP | INODE_LOOKUP | 1 | 4.00000 | 0.112 |
| Hard link | LINK | INODE_GETATTR | 1 | 3.00000 | 0.098 |
| Hard link | LINK | INODE_LINK | 1 | 1.00000 | 5.663 |
| List 2,000 names | LOOKUP | INODE_LOOKUP | 1 | 1.00000 | 0.099 |
| List 2,000 names | GETATTR | INODE_GETATTR | 1 | 1.00000 | 0.095 |
| List 2,000 names | READDIR | INODE_GETATTR | 1 | 1.00000 | 0.095 |
| List 2,000 names | READDIR | INODE_READDIR | 1 | 8.00000 | 0.197 |
| Stat | Background | CLIENT_HELLO | 1 | 0.00010 | 0.078 |
| Stat | Background | MEMBERSHIP_READ | 1 | 0.00020 | 0.112 |
| Stat | Background | MEMBERSHIP_READ | 2 | 0.00020 | 0.121 |
| Stat | Background | MEMBERSHIP_READ | 3 | 0.00010 | 0.120 |
| Open + close | Background | MEMBERSHIP_READ | 2 | 0.00100 | 0.101 |
| Open + close | Background | RAFT_MKFS / DELEGATION_NEXT | 1 | 0.00600 | 900.186 |
| Open + close | Background | MEMBERSHIP_READ | 3 | 0.00090 | 0.093 |
| Open + close | Background | MEMBERSHIP_READ | 1 | 0.00090 | 0.111 |
| Open + close | Background | SESSION / GET | 1 | 0.00640 | 0.092 |
| Open + close | Background | SESSION / COLLECT | 1 | 0.00010 | 0.741 |
| Read 4 KiB | Background | MEMBERSHIP_READ | 1 | 0.00110 | 0.083 |
| Read 4 KiB | Background | RAFT_MKFS / DELEGATION_NEXT | 1 | 0.00680 | 900.185 |
| Read 4 KiB | Background | MEMBERSHIP_READ | 2 | 0.00110 | 0.087 |
| Read 4 KiB | Background | MEMBERSHIP_READ | 3 | 0.00100 | 0.090 |
| Read 4 KiB | Background | SESSION / GET | 1 | 0.00640 | 0.094 |
| Read 4 KiB | Background | SESSION / COLLECT | 1 | 0.00220 | 1.327 |
| Write 4 KiB | Background | RAFT_MKFS / DELEGATION_NEXT | 1 | 0.02940 | 900.180 |
| Write 4 KiB | Background | MEMBERSHIP_READ | 1 | 0.00450 | 0.079 |
| Write 4 KiB | Background | MEMBERSHIP_READ | 2 | 0.00440 | 0.092 |
| Write 4 KiB | Background | MEMBERSHIP_READ | 3 | 0.00440 | 0.078 |
| Write 4 KiB | Background | CLIENT_HELLO | 2 | 0.00010 | 0.111 |
| Write 4 KiB | Background | SESSION / GET | 1 | 0.00640 | 0.096 |
| Write 4 KiB | Background | SESSION / COLLECT | 1 | 0.00230 | 1.306 |
| Write 4 KiB + fsync | Background | MEMBERSHIP_READ | 3 | 0.00550 | 0.076 |
| Write 4 KiB + fsync | Background | RAFT_MKFS / DELEGATION_NEXT | 1 | 0.03620 | 900.183 |
| Write 4 KiB + fsync | Background | MEMBERSHIP_READ | 1 | 0.00550 | 0.073 |
| Write 4 KiB + fsync | Background | MEMBERSHIP_READ | 2 | 0.00540 | 0.079 |
| Write 4 KiB + fsync | Background | CLIENT_HELLO | 3 | 0.00010 | 0.109 |
| Write 4 KiB + fsync | Background | SESSION / GET | 1 | 0.00640 | 0.100 |
| Write 4 KiB + fsync | Background | SESSION / COLLECT | 1 | 0.00430 | 1.346 |
| Append 4 KiB + fsync | Background | MEMBERSHIP_READ | 2 | 0.00700 | 0.074 |
| Append 4 KiB + fsync | Background | RAFT_MKFS / DELEGATION_NEXT | 1 | 0.04600 | 900.185 |
| Append 4 KiB + fsync | Background | MEMBERSHIP_READ | 3 | 0.00700 | 0.078 |
| Append 4 KiB + fsync | Background | MEMBERSHIP_READ | 1 | 0.00690 | 0.074 |
| Append 4 KiB + fsync | Background | SESSION / GET | 1 | 0.00640 | 0.096 |
| Append 4 KiB + fsync | Background | SESSION / COLLECT | 1 | 0.00440 | 1.225 |
| Mkdir | Background | MEMBERSHIP_READ | 2 | 0.00080 | 0.100 |
| Mkdir | Background | MEMBERSHIP_READ | 3 | 0.00080 | 0.114 |
| Mkdir | Background | MEMBERSHIP_READ | 1 | 0.00070 | 0.091 |
| Mkdir | Background | SESSION / GET | 1 | 0.00640 | 0.094 |
| Mkdir | Background | SESSION / COLLECT | 1 | 0.00440 | 1.342 |
| Rmdir | Background | MEMBERSHIP_READ | 2 | 0.00070 | 0.087 |
| Rmdir | Background | MEMBERSHIP_READ | 3 | 0.00060 | 0.104 |
| Rmdir | Background | MEMBERSHIP_READ | 1 | 0.00060 | 0.086 |
| Rmdir | Background | SESSION / GET | 1 | 0.00640 | 0.091 |
| Rmdir | Background | SESSION / COLLECT | 1 | 0.00440 | 1.360 |
| Rename within | Background | MEMBERSHIP_READ | 2 | 0.00250 | 0.091 |
| Rename within | Background | MEMBERSHIP_READ | 3 | 0.00240 | 0.112 |
| Rename within | Background | MEMBERSHIP_READ | 1 | 0.00240 | 0.095 |
| Rename within | Background | SESSION / GET | 1 | 0.00640 | 0.106 |
| Rename within | Background | SESSION / COLLECT | 1 | 0.00440 | 2.533 |
| Rename across | Background | MEMBERSHIP_READ | 2 | 0.00290 | 0.087 |
| Rename across | Background | MEMBERSHIP_READ | 3 | 0.00280 | 0.120 |
| Rename across | Background | MEMBERSHIP_READ | 1 | 0.00280 | 0.107 |
| Rename across | Background | SESSION / GET | 1 | 0.00640 | 0.097 |
| Rename across | Background | SESSION / COLLECT | 1 | 0.00450 | 1.205 |
| Unlink | Background | MEMBERSHIP_READ | 3 | 0.00290 | 0.127 |
| Unlink | Background | MEMBERSHIP_READ | 1 | 0.00290 | 0.100 |
| Unlink | Background | MEMBERSHIP_READ | 2 | 0.00280 | 0.096 |
| Unlink | Background | SESSION / GET | 1 | 0.00640 | 0.093 |
| Unlink | Background | SESSION / COLLECT | 1 | 0.00570 | 1.465 |
| Chmod | Background | RAFT_MKFS / DELEGATION_NEXT | 1 | 0.01060 | 900.186 |
| Chmod | Background | MEMBERSHIP_READ | 1 | 0.00160 | 0.092 |
| Chmod | Background | MEMBERSHIP_READ | 2 | 0.00160 | 0.082 |
| Chmod | Background | MEMBERSHIP_READ | 3 | 0.00160 | 0.101 |
| Chmod | Background | SESSION / GET | 1 | 0.00640 | 0.085 |
| Chmod | Background | SESSION / COLLECT | 1 | 0.00570 | 1.102 |
| Truncate to zero | Background | MEMBERSHIP_READ | 2 | 0.00180 | 0.079 |
| Truncate to zero | Background | RAFT_MKFS / DELEGATION_NEXT | 1 | 0.01180 | 900.188 |
| Truncate to zero | Background | MEMBERSHIP_READ | 3 | 0.00180 | 0.113 |
| Truncate to zero | Background | MEMBERSHIP_READ | 1 | 0.00180 | 0.090 |
| Truncate to zero | Background | SESSION / GET | 1 | 0.00640 | 0.092 |
| Truncate to zero | Background | SESSION / COLLECT | 1 | 0.00570 | 1.358 |
| Symlink + readlink | Background | MEMBERSHIP_READ | 3 | 0.00070 | 0.104 |
| Symlink + readlink | Background | MEMBERSHIP_READ | 1 | 0.00070 | 0.086 |
| Symlink + readlink | Background | MEMBERSHIP_READ | 2 | 0.00070 | 0.074 |
| Symlink + readlink | Background | SESSION / GET | 1 | 0.00640 | 0.094 |
| Symlink + readlink | Background | SESSION / COLLECT | 1 | 0.00570 | 1.183 |
| Hard link | Background | MEMBERSHIP_READ | 3 | 0.00250 | 0.105 |
| Hard link | Background | MEMBERSHIP_READ | 1 | 0.00250 | 0.095 |
| Hard link | Background | MEMBERSHIP_READ | 2 | 0.00240 | 0.087 |
| Hard link | Background | SESSION / GET | 1 | 0.00640 | 0.094 |
| Hard link | Background | SESSION / COLLECT | 1 | 0.00570 | 1.413 |
| List 2,000 names | Background | MEMBERSHIP_READ | 2 | 0.00417 | 0.077 |
| List 2,000 names | Background | MEMBERSHIP_READ | 3 | 0.00417 | 0.141 |
| List 2,000 names | Background | MEMBERSHIP_READ | 1 | 0.00417 | 0.152 |

Every timing and count above is measured. A kernel label marked NOTRUN means that worker sent the request without a FUSE ID, so the exact parent callback is unknown. These rows retain the worker's measured file and data traffic for the operation window. Background rows are shown separately at the end and are excluded from Table 3. They are membership reads, delegation polling, session GET and COLLECT, and connection setup on threads outside a kernel callback.

All 20,000 single-thread fsync callbacks had exactly one DATA_COMMIT per member fully inside the callback. These worker sends are labeled FSYNC because the intervals matched unambiguously and the client launches and waits for the three jobs in `src/client/data_commit.c`, lines 610–627. The three jobs run concurrently.

## 3 · Where one thread spent its time

| Operation | Exchanges per call | Of these near 3 ms (2–4 ms) | Summed exchange ms | Time outside exchanges, ms |
| --- | --- | --- | --- | --- |
| Stat | 3.0000 | 0.0000 | 0.290 | 0.060 |
| Open + close | 8.0002 | 0.0000 | 4.002 | 0.053 |
| Read 4 KiB | 11.0696 | 0.0000 | 4.293 | 0.125 |
| Write 4 KiB | 19.8220 | 3.9999 | 30.102 | 0.096 |
| Write 4 KiB + fsync | 22.1422 | 5.0000 | 37.494 | 0.173 |
| Append 4 KiB + fsync | 21.9204 | 5.0000 | 31.218 | 0.685 |
| Mkdir | 4.0000 | 0.0000 | 2.016 | 0.167 |
| Rmdir | 4.5703 | 0.0000 | 1.620 | 0.131 |
| Rename within | 10.0000 | 0.0000 | 6.931 | 0.247 |
| Rename across | 11.0000 | 0.0000 | 8.072 | 0.259 |
| Unlink | 5.0000 | 0.0000 | 8.264 | 0.147 |
| Chmod | 11.0000 | 0.0000 | 4.507 | 0.193 |
| Truncate to zero | 12.0000 | 0.0000 | 4.987 | 0.270 |
| Symlink + readlink | 8.0000 | 0.0000 | 1.737 | 0.175 |
| Hard link | 8.0000 | 0.0000 | 6.722 | 0.526 |
| List 2,000 names | 11.0000 | 0.0000 | 1.864 | 1.440 |

These are means per call. For “near 3 ms” I classified each occurrence of a request type within a kernel request by its median delay across the cell, pooling members. For worker sends without a direct callback ID, I used the median per type and member in that operation. I then divided the number of such exchanges by the number of calls. This keeps, for example, a fast first query and a slower second query separate. The next table also gives the count using each individual duration.

| Operation | Individual 2–4 ms waits/call | Worker sends without FUSE ID/call | Background sends/call | Mean wall ms | Overlapping or asynchronous ms |
| --- | --- | --- | --- | --- | --- |
| Stat | 0.0000 | 0.0000 | 0.0006 | 0.349 | 0.000 |
| Open + close | 0.4843 | 0.0000 | 0.0153 | 2.647 | 1.408 |
| Read 4 KiB | 0.2470 | 1.0696 | 0.0186 | 3.002 | 1.416 |
| Write 4 KiB | 3.2275 | 2.8220 | 0.0515 | 13.193 | 17.004 |
| Write 4 KiB + fsync | 5.6215 | 2.1416 | 0.0634 | 16.274 | 21.392 |
| Append 4 KiB + fsync | 4.2474 | 1.0000 | 0.0777 | 20.689 | 11.215 |
| Mkdir | 0.2532 | 0.0000 | 0.0131 | 2.183 | 0.000 |
| Rmdir | 0.0831 | 0.0000 | 0.0127 | 1.751 | 0.000 |
| Rename within | 0.0241 | 0.0000 | 0.0181 | 7.177 | 0.000 |
| Rename across | 0.0018 | 0.0000 | 0.0194 | 8.331 | 0.000 |
| Unlink | 0.0031 | 0.0000 | 0.0207 | 8.411 | 0.000 |
| Chmod | 0.0121 | 0.0000 | 0.0275 | 4.700 | 0.000 |
| Truncate to zero | 0.2762 | 0.0000 | 0.0293 | 5.257 | 0.000 |
| Symlink + readlink | 0.0025 | 0.0000 | 0.0142 | 1.913 | 0.000 |
| Hard link | 0.0239 | 0.0000 | 0.0195 | 7.248 | 0.000 |
| List 2,000 names | 0.0000 | 0.0000 | 0.0125 | 3.303 | 0.000 |

Summed exchange time includes every included wait, even when the kernel returns before the mount finishes RELEASE. Outside time is the portion of the caller's wall time not covered by the union of included wait intervals. The last column is summed waits minus that covered time. It explains why summed waits plus outside time can exceed wall time. Worker sends without a FUSE ID are counted by operation window, so the resulting per-call cost includes asynchronous activity. The corresponding callback-only breakdown is in the raw analysis CSVs.

## Method and commands

EFS `devel` at `7a1711b8fcea05ed47955c56dbe278e2334f2167`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 64 GiB quota per member. Each cell ran once with the verified binaries from L. I checked group 0 and group 2 with `efs-mgmt raft-status` on each member before and after each cell. Member 1 led both throughout the boundary checks.

The plain preparation mount made 24 directories, each with 2,000 empty and 200 nonempty 4,096-byte files. It made 24 more directories of exactly 2,000 names for listing and separate working directories for each writer and thread count. It detached before the instrumented mount started. Each operation ran first at 1 thread and then 24, with 10,000 calls in all per cell except 240 full listings. Each thread had its own directory and cycled through existing names for stat, open, read, append and chmod. Appends used O_APPEND, one write and fsync. New files used exclusive create. Rename within the directory consumed the close-only writes, cross-directory rename moved those files again, and unlink removed the moved names. The files truncated to zero came from the fsync writes. The rmdir cells used the empty directories created by mkdir. Symlinks had a fixed target and each readlink checked its result.

The C workers used CLOCK_MONOTONIC around the full sequence and began at a common barrier. Rates divide completions by the first start to last return. Medians use the middle pair and p99 uses the nearest rank. The observer added no product changes. It recorded FUSE request and reply IDs, worker threads and kernel opcodes plus numeric message selectors and send and answer times for the three member sockets. Each delay runs from the return of the send through receipt of the full response. I matched the descriptor and send timestamp, then required the FUSE ID and worker to agree and the exchange to fit inside the callback. Every send inside the measured windows had a matching answer. Two unmatched startup frames preceded the first worker. Captures include 1.5 seconds after the worker exits for late replies. The raw files retain sends and replies outside these windows too.

These are the original driver commands on the Mac. The saved scripts for each run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd "/Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the/nextm"
python3 -Bu run.py m1 >m1.log 2>&1
```

```sh
python3 -B decode.py
python3 -B worker.py
python3 -B report1.py --publish
```
