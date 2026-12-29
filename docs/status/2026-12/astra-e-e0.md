# Astra E0 shared cluster

State as of the date of this page; whether the cluster on fcstor012 still runs was not checked on December 28, 2026.

On 2026-12-23, stock devel commit `f3ef950d96c3d615e9942f61d5509883f5839c8d` was built on fcstor012 with `make -j8 all` and private libfuse 3.18.3. The shared build is `/home/erbmi1/efs/src/f3ef950d96c3-astra`. The compressed Git archive checksum matched after transfer. Archive builds report unknown Git metadata at runtime.

Cluster `8b64b225e412d5af` stays running on fcstor012 for E1–E6. All members use TCP, discovery port 0, and 34,359,738,368 bytes of quota each. At 21:23 UTC, all three were up from fstor007 with zero EFS-reported bytes used per store.

| Check | Exact call | EFS result | Local result | Same or different |
| --- | --- | --- | --- | --- |
| Drive and port preflight | `findmnt -n -T /data1/NN`, `df -B1 /data1/{02,03,07}`, `fuser -vmM /data1/NN`, `ss -Han '( sport = :23840 or sport = :23841 or sport = :23842 )'` | NOTRUN (host-only check) | Three distinct XFS mounts. Free bytes for 02/03/07 were 7,573,402,292,224 / 7,666,627,817,472 / 7,668,071,809,024. No process IDs or sockets reported for the selected drives and ports. | N/A |
| Stock build | `pkg-config --modversion fuse3`, `make -j8 all`, `ldd efs-fuse` | NOTRUN (host-only check) | libfuse 3.18.3, make exit 0, runtime link resolved to private libfuse on both hosts. | N/A |
| Seed initialization once | `efsd --init-cluster 10.1.223.66:23840 /data1/02/astra-e /data1/02/astra-e --discovery-port 0` | Exit 0. Fresh empty seed founded node 1. | NOTRUN (cluster-specific) | N/A |
| Seed and join | `efsd 10.1.223.66:23840 /data1/02/astra-e --quota 32G --discovery-port 0`; `efsd --join 10.1.223.66:23840 --listen 10.1.223.66:23841 /data1/03/astra-e --quota 32G --discovery-port 0`; `efsd --join 10.1.223.66:23840 --listen 10.1.223.66:23842 /data1/07/astra-e --quota 32G --discovery-port 0` | All three screen processes listening. | NOTRUN (cluster-specific) | N/A |
| Remote cluster health | `EFS_TRANSPORT=tcp timeout 15 efs-mgmt status 10.1.223.66:PORT` from fstor007, separately for 23840, 23841 and 23842 | Exit 0 each. All report OK, 3 up, 0 down, full protection, two metadata groups with leaders, and 0 bytes used on each store. | NOTRUN (cluster-specific) | N/A |
| Root inode | `EFS_TRANSPORT=tcp timeout 15 efs-mgmt raft-getattr 10.1.223.66:23840` from fstor007 | Exit 0, status 0, inode 1, mode 040755, nlink 2, size 0. | NOTRUN (cluster-specific) | N/A |
| Format and mount | `efs-mgmt raft-mkfs`; mount-level POSIX probes | NOTRUN (root already readable after automatic formation; worker mounts belong to E1–E6). | NOTRUN (outside E0 cluster bring-up) | N/A |

The retained stores are `/data1/02/astra-e`, `/data1/03/astra-e`, and `/data1/07/astra-e`. The screen names are `astra-e-e0-02`, `astra-e-e0-03`, and `astra-e-e0-07`. Their TMPDIR is `/home/erbmi1/efs/astra-e-e0-tmp`. No E0 mount or local test directory was created on fstor007.

Server evidence is retained at `/home/erbmi1/orcd/scratch/efs/astra-e-e0`. SHA-256 values for the three member logs are snapshots at 21:23 UTC while the logs were live.

```text
b8662d2182d2f4808f6430e63b495edd0ed8de288009401baa7c83e32743e8f8  source.tar.gz
69ea369c26aad655bce1a258ff4920b2d9270082319993088ded44ea827fe7e6  build.log
8e9858b921df3dfdef7f4ab2d887cd43865f44a750222612707b3a5f5df0ae74  preflight.log
e5d0f65dca82d4e0aecf7981321272ffefdb5dbe1f2bf5a9a4a325d64570314d  init.log
fd239747e0f36954aae94549625a71b841399915f0e6d00da7db8eede5244020  02.log
827bc93def7c46fa1a3007705b1e8db744b6e5aa9b29f0ba1534796304fc4224  03.log
631924126137dfdb72adb8857d06004387ef4d49ce501d95da24ba8c55218bf4  07.log
f11b8a08ac899a3b7f4ad18afa19f1b5716764aa6f003c59cf91710c8072a764  /home/erbmi1/efs/src/f3ef950d96c3-astra/efsd
801f6c13469dbbc7e6e02127fca31324d976a6a6b5e97945b6c167119e9f032a  /home/erbmi1/efs/src/f3ef950d96c3-astra/efs-mgmt
452ae8df4890c26ff0051bf96df884805e64d9839c862c7d0b042907fca3ac22  /home/erbmi1/efs/src/f3ef950d96c3-astra/efs-fuse
```

Local evidence is retained under `/Users/mike/Documents/Codex/2026-12-23/astra-assigns-e0-cluster-as-sol/work/`. SHA-256 values follow.

```text
a72d3f7d487dda964c081f6e843bc9ab062740116367d24d29cf7cdeb55159ea  preflight.txt
c13c46b3c5f91022e70056c197813340d78d02544af0936e2559414856c09913  client-preflight.txt
909433066759ead09ca8616bd63ca73bc7c6e15e56ed17918f1ca2203fc244a4  client-status.txt
34312d50ea8f6906287e1bc3ee0688b51f4a1af2ab6512060e25b93c38489749  raft-getattr.txt
80430d78381c497b9e2caf12f1df8f34986974f9965cb482a7e3b63f366b80cd  server-evidence.txt
4f355c125875dfb554cf86be4daba058e359ed612d9b1611275b98bda87af47c  start-e0.sh
b8662d2182d2f4808f6430e63b495edd0ed8de288009401baa7c83e32743e8f8  f3ef950d96c3-astra.tar.gz
```
