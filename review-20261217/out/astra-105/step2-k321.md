# K321 · mounted direct reads and benchmark diagnosis

**Drop K321 for 1.0.5.** The largest CPU share in both functions together was 36/3,434 = 1.048% on fcstor008. The largest share on the global atomic lines alone was 0.087%. This is one nine-second stock run on 29 December 2026.

## Step 2a · 112 readers

Three members running v1.0.2-alpha (`4cdd730c418f`) over mlx5_2. fcstor007 led groups 0 and 2 at the start. Each server profile is limited to its own efsd PID over the full common nine-second span. Each socket column was the same at all three snapshots, taken at about +2, +4 and +6 s. All counts are established TCP sockets owned by that efsd. Inbound is the subset on its listen port, and from 004 is the subset of inbound with peer 172.16.223.58. These include RDMA control sockets. The snapshots do not count live QPs, active requests or unique threads.

| Member | Samples | reserve | unreserve | Union | Global lines | All | Inbound | From 004 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fcstor007 | 187755 | 81 (0.043%) | 18 (0.010%) | 99 (0.053%) | 7 (0.004%) | 466 | 460 | 448 |
| fcstor008 | 3434 | 25 (0.728%) | 11 (0.320%) | 36 (1.048%) | 3 (0.087%) | 316 | 309 | 305 |
| fcstor009 | 3224 | 18 (0.558%) | 2 (0.062%) | 20 (0.620%) | 2 (0.062%) | 294 | 287 | 283 |

On fcstor004 each of seven mounts ran 16 synchronous readers using distinct 8 MiB files, mmap-aligned 64 KiB buffers, O_DIRECT and cycling offsets. The barrier aligned the start across mounts. All 231,732 reads passed length and first/last byte checks. The latest worker started 13.4 ms into the scheduled interval. All finished within 4.8 ms of its end. Mounts revoked successfully and all processes exited 0.

| Mount | Reads | Minimum per worker | Maximum per worker |
| --- | ---: | ---: | ---: |
| m0 | 33131 | 2021 | 2292 |
| m1 | 32734 | 1955 | 2371 |
| m2 | 32825 | 2017 | 2081 |
| m3 | 33025 | 1965 | 2398 |
| m4 | 33420 | 2006 | 2185 |
| m5 | 33415 | 2032 | 2378 |
| m6 | 33182 | 2019 | 2310 |

Source attribution uses the stock `efsd` binary. Convert `perf script` offsets with `nm`, subtract one byte on non-leaf return addresses and use `addr2line -a -i -e efsd` for inlined lines in `src/common/rdma_message.c`. Count a stack once for lines 90–100, 101–105 or the union, respectively. Global is the subset on lines 93, 96–97 and 104. Unmapped frames remain in the denominator. Sampling can miss short instructions, lost callers and contention charged to adjacent lines. No alternative budget scheme, cache coherence traffic or throughput change measured. This load differs from the original 32-worker tool experiment.

## Step 2b · why discovery succeeded and the upgrade failed

| Step 0 net workers | Nodes discovered | Successful chunks | Failed chunks | Bytes | Exit |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 3 | 0 | 39,860,231 | 0 | 1 |
| 8 | 3 | 0 | 18,891,282 | 0 | 1 |
| 32 | 3 | 0 | 17,593,410 | 0 | 1 |

**Confirmed on all three members.** The retained `daemon.log` files each show ten “connection that named no cluster: 55” refusals from 172.16.223.58, the client. First refusals on 29 December UTC were 15:44:21.033 on fcstor007, 15:44:21.037 on fcstor008 and 15:44:21.037 on fcstor009. The refusal logger in `src/common/protocol.c:993–997` prints the first ten and then only every thousandth. These are evidence of the failed message type, not a count of all rejected attempts. Its generic install advice is triggered by comparing the reported detail, here message 55, with protocol 28. Both ends used the same tag.

**The pool sends a hello with cluster zero.** At the tag, `src/client/efs_bench.c:1368–1382` in `main` initializes the network benchmark with `efs_client_discover_nodes` and proceeds to the workers. It skips the `efs_client_view_mount()` call in `published_client_start` at 425–427. Discovery uses LIST_NODES and initializes the pool (`src/client/node_cache.c:1704–1756`). It never sets the mounted identity. The successful committed view normally calls `efs_declare_mounted(m.cluster)` at line 363.

`efs_client_conn_get` does declare the connection before the upgrade (node_cache.c:1148, 1175–1184). The earlier missing-hello explanation in closed K419 is distinct. In `src/common/protocol.c:849–863, 912–931` the default features and mounted cluster are zero. In `efs_decl_gate_frame` at 1055–1058 a hello with no cluster and neither SERVER nor ADMIN is accepted but limited. On a formed member, lines 1089–1092 permit HEARTBEAT, LIST_NODES, MEMBERSHIP_READ and RAFT_STATUS only. RDMA_SETUP is type 55 (`include/efs/protocol.h:96`). The handler closes without replying (`src/server/handler.c:380–395`), before server setup at line 1668. In `src/common/rdma.c:1284–1291` the missing reply fails the upgrade and triggers “segmented RDMA setup failed or incompatible peer”. A broken upgrade or strict RDMA prevents fallback. That client line by itself combines several failure causes.

**BENCH_OK is an unconditional label.** `put_chunk_fanout` skips down peers and NULL checkouts (efs_bench.c:141, 167–169, 201–202), then returns EFS_ERR_NO_QUORUM for fewer than two ACKs at 350. In `worker_main`, lines 382–397, the loop increments failed chunks until the deadline. Millions of failures include fast skips during cooldown. They do not represent millions of handshakes. `main` sums the results at 1449–1453, always prints BENCH_OK at 1466–1471 and returns 1 at 1522 when `ok == 0 || fail != 0`. No tool or protocol repair was made. K398 describes the cluster identity gate and K578 covers a different published-write issue.

## Repeat commands

Use the [stock build and three-member commands](step0.md#how-to-repeat-the-stock-measurements) with a fresh private name under ORCD screen and exclusive performance holds, store slot 09, seed `172.16.223.61:24361`, joiners `172.16.223.62:24362` and `172.16.223.63:24363`. After three-member formation wait 60 s. Use RDMA on mlx5_2. Run seven foreground mounts on fcstor004 with `./efs-fuse "$ENDPOINT" "$M/m$i" -f -ofsname=none,subtype=efs-fuse`, rotating endpoints in that order starting with m0. Use a new shared subdirectory C under the stock build for the start signal and span. Save this driver in the private run directory as `readers.py`. Run `python3 readers.py "$M" "$C" prepare`, start the member recorders, then `python3 readers.py "$M" "$C" go`.

```python
import concurrent.futures as cf,mmap,os,time,sys,threading
from pathlib import Path
m=Path(sys.argv[1]); C=Path(sys.argv[2])
def seed(j):
    (m/('m%d'%j)/('reads%d'%j)).mkdir()
    for k in range(16):
        with target(j*16+k).open('xb') as f:
            assert f.write(bytes([j*16+k+1])*8388608)==8388608
            f.flush();os.fsync(f.fileno())
def target(i):
    return m/('m%d'%(i//16))/('reads%d'%(i//16))/('file%d'%i)
if sys.argv[3]=='prepare':
    with cf.ThreadPoolExecutor(max_workers=7) as p:list(p.map(seed,range(7)))
    sys.exit(0)
def ready():
    times.append(time.time()+12)
    (C/'spans').write_text('net112 %.9f %.9f\n'%(times[0],times[0]+9))
    (C/'start').touch()
times=[];gate=threading.Barrier(112,action=ready,timeout=60)
def work(i):
    fd=os.open(target(i),os.O_DIRECT|os.O_RDONLY)
    buf=mmap.mmap(-1,65536)
    try:
        gate.wait()
        at=times[0]
        time.sleep(max(0,at-time.time()))
        begin=time.time()
        n=0
        while time.time()<at+9:
            r=os.preadv(fd,[buf],(n%128)*65536)
            assert r==65536 and buf[0]==i+1 and buf[-1]==i+1
            n+=1
        return n,begin-at,time.time()-at
    finally:
        buf.close()
        os.close(fd)
with cf.ThreadPoolExecutor(max_workers=112) as p:results=list(p.map(work,range(112)))
for j in range(7):
    a,b,c=zip(*results[16*j:16*j+16])
    print('READS',j,sum(a),min(a),max(a),round(max(b),6),round(max(c),6))
assert min(v[0] for v in results)>0
```

On each member save the monotonic and real clock pair beside the recording. Start the first command in the background. Once the shared start flag exists, run the second at +2, +4 and +6 seconds relative to the span. Stop only that recorder with SIGINT after the readers finish.

```sh
perf record -k 1 -e cpu-clock -c 1000000 -g -p "$daemon" -o "$R/cpu.data"
ss -ntpH | awk -v want="pid=$daemon," '$1=="ESTAB" && index($0,want)'
perf script --no-inline -i "$R/cpu.data" -F tid,time,event,ip,sym,symoff,dso
nm efsd
addr2line -a -i -e efsd < "$R/pcs"
```

Feed one hexadecimal address per line from the mapped symbols to addr2line. For 2b inspect the existing Step 0 logs only. The original invocation was `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2 ./efs-bench 172.16.223.61:24381 --time 9 --workers "$N"` with N = 1, 8 and 32. It was not repeated.

```sh
OLD=/tmp/efs/logs/4cdd730c418f/astra105-step0
grep -E 'bench net|segmented RDMA setup|per_server_bytes|BENCH_OK' "$OLD"/net{1,8,32}.log
grep -F 'connection that named no cluster: 55' "$OLD/daemon.log"
```
