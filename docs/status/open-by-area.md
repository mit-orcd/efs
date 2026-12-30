# Open rows by area

[307 rows](index/k-by-area.md) are not closed on Dec 30, 2026 ([counts by state](index/k-by-state.md)). The [generated table by area](index/k-by-area.md) puts each of them in one area. A row goes to the first area whose words occur in its Kind line, then in its title. The test-tool words count only at the start of the Kind line. A row that names no part of the system but is about speed or telemetry goes to that area. The rest are under "Other rows".

## Client (the mount)

[107 open rows](index/k-by-area.md#client-the-mount-107) are about the mount, the program that turns a program's POSIX calls into requests to the servers. They include calls that return an error although the change was made, or that return `EIO` while servers are silent. They include `open()` of an unrelated file that fails with `EIO` after 30 s while a server does not answer ([K554](k/K554.md)). They also include waits that are longer than they need to be, and answers that differ from what Linux returns. [Table](index/k-by-area.md#client-the-mount-107).

## Metadata store and metadata database

[56 open rows](index/k-by-area.md#metadata-store-and-metadata-database-56) are about the metadata: names, directories, attributes and the store that keeps them. They include a directory that is split or moved between metadata groups, and metadata that can differ between servers after a failure. Some are about the metadata database that later releases separate from the file servers. [Table](index/k-by-area.md#metadata-store-and-metadata-database-56).

## Server and members

[35 open rows](index/k-by-area.md#server-and-members-35) are about a server and the members that hold data. They include calls that fail or wait when one member is stopped, stalled or slow. They include recovery after a stop, and sessions of mounts that ended. [Table](index/k-by-area.md#server-and-members-35).

## Storage, packing and reclaim

[30 open rows](index/k-by-area.md#storage-packing-and-reclaim-30) are about the data on the drives: fragments, packed small files, reclaim of space of deleted files, and full stores. They include space that never returns after a lost reclaim journal ([K380](k/K380.md)). They include what `fsync()` and `write()` return when a store is full. [Table](index/k-by-area.md#storage-packing-and-reclaim-30).

## Raft, membership and cluster formation

[24 open rows](index/k-by-area.md#raft-membership-and-cluster-formation-24) are about how the servers agree and stay a cluster: leaders, elections, snapshots, joining and adding a server. They include a leader that stays leader while it commits nothing, and snapshots sent to a member that cannot import them. [Table](index/k-by-area.md#raft-membership-and-cluster-formation-24).

## Speed and telemetry, part of the system not named

[19 open rows](index/k-by-area.md#speed-and-telemetry-part-of-the-system-not-named-19) are about speed or telemetry, and neither their Kind line nor their title names a part of the system. Many say "speed, not measured": shared counters and locks that every call updates. Others are about requests a call sends that could be saved, such as `ls -l`, which sends two lookups and one attribute request per entry ([K654](k/K654.md)). [Table](index/k-by-area.md#speed-and-telemetry-part-of-the-system-not-named-19).

## Transport and connections

[15 open rows](index/k-by-area.md#transport-and-connections-15) are about connections between mounts and members, over TCP or RDMA. They include one mount that keeps many connections to each member, so that many mounts fill a member's limit ([K460](k/K460.md)). They include copies of messages over RDMA, and `stat()` of a file another mount holds open that is slow or returns `EIO`. [Table](index/k-by-area.md#transport-and-connections-15).

## Test tools and test infrastructure

[10 open rows](index/k-by-area.md#test-tools-and-test-infrastructure-10) are about tests and test tools, not about what a program sees. They include tests that fail once under load, tests that miss their time limits, and `efs-bench`, which can end with an error or report success without a connection. [Table](index/k-by-area.md#test-tools-and-test-infrastructure-10).

## Other rows

[9 open rows](index/k-by-area.md#other-rows-9) name no area in their Kind line or title. They include `open()` with `O_CREAT` and `O_EXCL` that once returned `EEXIST` on a new name, long ago ([K12](k/K012.md)). They include a `truncate()` that returned `EIO` and can still cut the file later ([K655](k/K655.md)), and a log line that prints the wrong time ([K551](k/K551.md)). [Table](index/k-by-area.md#other-rows-9).

## Operations and operator tools

[2 open rows](index/k-by-area.md#operations-and-operator-tools-2) are about operating a cluster. One is a server whose data drive has failed and cannot come back with a new, empty drive ([K495](k/K495.md)). The other is a plain resync that merges into a damaged store ([K661](k/K661.md)). [Table](index/k-by-area.md#operations-and-operator-tools-2).
