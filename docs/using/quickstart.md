# Quick start — write your first file

This demo runs three EFS servers and one mount on a single Linux machine.
It is for disposable data: three processes on one host do not provide
independent failure protection. For a cluster on separate hosts, use the
[user guide](alpha-1.0-guide.md).

## Before you start

Build EFS using the [build instructions](../../README.md#build-and-start).
You need a usable `/dev/fuse`, `fusermount3`, permission to mount, Python ≥3.9
and Linux pidfd support. The build needs libibverbs even though this demo
uses TCP.

Use **free ports 17432–17434**. The server wrapper can stop an existing daemon
on a reused port or storage path, so do not run this example over a cluster
already using them.

The storage directory must support `O_DIRECT` (for example, on ext4 or XFS)
and have free space above the startup reserve. A small tmpfs is unsuitable.
The example uses `$HOME`; set `EFS_DEMO_DIR` to another existing directory
on a suitable disk if needed. The three servers share that disk, so their
automatic quotas overlap; this is not a production capacity layout.

## 1. Start three servers

Run from the built checkout, in the same shell throughout:

```bash
export EFS_TRANSPORT=tcp &&
EFS_DEMO_ROOT=$(mktemp -d "${EFS_DEMO_DIR:-$HOME}/efs-demo.XXXXXX") &&
./scripts/server.sh init 127.0.0.1:17432 "$EFS_DEMO_ROOT/s1" &&
./scripts/server.sh 127.0.0.1:17432 "$EFS_DEMO_ROOT/s1" &&
./scripts/server.sh 127.0.0.1:17433 "$EFS_DEMO_ROOT/s2" 127.0.0.1:17432 &&
./scripts/server.sh 127.0.0.1:17434 "$EFS_DEMO_ROOT/s3" 127.0.0.1:17432
```

`init` creates the cluster, once; the others join the first server. It forms
automatically when all three are present—no cluster file or node IDs to set.
The second server may warn that no join success has been logged yet; it is
waiting for the third. Logs are under `$EFS_DEMO_ROOT/s*/log/efsd.log`.

Check readiness before mounting:

```bash
./efs-mgmt status 127.0.0.1:17432
```

Wait for all three members, `Cluster state: OK` and `Protection: full`.
If they do not appear, check the server logs before continuing.

## 2. Mount and write a file

```bash
mnt="${EFS_DEMO_ROOT:?complete step 1 first}/mnt" &&
mkdir -p "$mnt" &&
./scripts/client.sh 127.0.0.1:17432 "$mnt" &&
mountpoint -q "$mnt" &&
echo hello > "$mnt/world.txt" &&
cat "$mnt/world.txt"
```

The last command prints `hello`. Keep the `&&`: without it a failed mount
leaves `echo` writing into the empty local directory, and `cat` still prints
`hello`. `mountpoint -q` is the check `client.sh` itself makes after a mount.
The client needs only one server address;
it discovers the other members. Each directory also has the hidden `.efs`
command directory. Try `"$EFS_DEMO_ROOT/mnt/.efs/help"` to see its commands.

## 3. Stop safely

Stop the client before the servers. This command sequence stops at the first
error; if client stop fails, keep the servers available and resolve it before
continuing:

```bash
./scripts/client.sh stop "${EFS_DEMO_ROOT:?}/mnt" &&
./scripts/server.sh stop "$EFS_DEMO_ROOT/s1" &&
./scripts/server.sh stop "$EFS_DEMO_ROOT/s2" &&
./scripts/server.sh stop "$EFS_DEMO_ROOT/s3"
```

The data stays in `$EFS_DEMO_ROOT`. Restart a server on the same endpoint
and storage path; membership is saved, so no join address is needed.

## Next steps

- [User guide](alpha-1.0-guide.md): separate hosts, adding nodes and failure behavior.
- [Configuration reference](power-user.md): RDMA, storage headroom and quotas.
- [Operations reference](../operations/operations.md): stop failures and management commands.
- [Illustrated tour](../illustrated/index.html): see how files and parity are distributed.
