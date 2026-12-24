#!/bin/bash
# k05_session_fence_gate.sh REL DIR [PORT]
#
# K5 (W134 with W72) cluster gate: a private 3-daemon TCP cluster, two FUSE
# mounts A and B, the core POSIX suite on A, then `efs-mgmt raft-session
# fence` of A's mount session. Every later mutation on A must fail EIO
# (FENCED, never resent under the old epoch); listdir()/stat() on A still work; read() on an fd opened before
# the fence returns EIO (D92); and
# B keeps mutating normally. Then, one call at a time, each on a freshly
# fenced A (A is remounted at the same path), by path and by open descriptor:
# EIO, nothing changed as seen from B, B keeps working, and whether A's "fenced"
# line appeared during that call (reach=server: a member refused it; a mount
# already latched refuses alone, reach=client-only). K05_CONTROL=1 runs those
# calls with no fence: each must return 0 and B must see it. K05_CASES=a,b
# limits them. The mmap-msync case prints NOTRUN while mmap(MAP_SHARED) is refused (ENODEV, direct I/O): it has no
# mapping to store into. Ends by stopping everything and deleting DIR.
#
# REL is a built tree (efsd, efs-fuse, efs-mgmt, scripts/, tests/). DIR must
# not exist or be empty and be writable by this user (on efs2:
# `sudo install -d -o $USER /data1/k05`); it is deleted at the end. Ports PORT+1..PORT+3
# (default 18600 -> 18601-18603). EFS_TRANSPORT (default tcp) and K05_ADDR
# (default 127.0.0.1; an RDMA run needs an address on the RDMA device) pick
# the transport and the members' address.
# Never point this at a shared cluster: it formats its own stores.
#
# Output: one "CHECK <name> PASS|FAIL <detail>" line per check and a final
# "GATE PASS|FAIL". A mount that is not an EFS mount ends the gate at once. Raw daemon/client logs stay in DIR/logs until cleanup;
# set K05_KEEP=1 to keep DIR (e.g. to inspect a failure).
set -u
REL=$(cd "$1" && pwd); D=$2; PORT=${3:-18600}
# the mounts: under DIR, but /data1/efs/mounts/<run>/... when DIR is in a run directory (tests/store_root.py mount_path)
case $D in /data1/efs/runs/*) M=/data1/efs/mounts/${D#/data1/efs/runs/};; /data1/[0-9][0-9]/*) M=${EFS_MOUNT_ROOT:+$EFS_MOUNT_ROOT/${D#/data1/??/}}; M=${M:-$D};; *) M=$D;; esac
ADDR=${K05_ADDR:-127.0.0.1}
export EFS_TRANSPORT=${EFS_TRANSPORT:-tcp}
POSIX_JOBS=${K05_POSIX_JOBS:-2}
fails=0
check() { # name rc detail
    if [ "$2" = 0 ]; then echo "CHECK $1 PASS ${3:-}"; else echo "CHECK $1 FAIL ${3:-}"; fails=$((fails+1)); fi
}
stop_all() {
    # A fenced mount can never publish its unwritten data (that is the point
    # of the fence), so A is detached with an explicit discard.
    (cd "$REL" && ./scripts/client.sh stop --force-discard "$M/mntA" >/dev/null 2>&1)
    (cd "$REL" && ./scripts/client.sh stop "$M/mntB" >/dev/null 2>&1)
    for m in "$M/mntA" "$M/mntB"; do mountpoint -q "$m" && fusermount3 -uz "$m" 2>/dev/null; done
    for i in 1 2 3; do kill "$(cat "$D/logs/n$i.pid" 2>/dev/null)" 2>/dev/null; done
    sleep 3
    for i in 1 2 3; do kill -9 "$(cat "$D/logs/n$i.pid" 2>/dev/null)" 2>/dev/null; done
}
cleanup() {
    stop_all
    if [ -s "$D/logs/lazy" ]; then sed 's/^/LAZY UNMOUNT: /' "$D/logs/lazy"; else echo "no lazy unmount"; fi
    if [ "${K05_KEEP:-0}" = 1 ]; then echo "kept $D"; return; fi
    if command -v edelete >/dev/null 2>&1; then
        [ ! -e "$D" ] || edelete --force --delete "$D" >/dev/null
    else
        rm -rf -- "$D"
    fi
    rm -f "$M"/.efs-mnt?.lock 2>/dev/null
    # The parent (e.g. /data1) may only be writable by root; DIR was then
    # created by root and handed to this user, so remove the empty top too.
    [ ! -e "$D" ] || rmdir "$D" 2>/dev/null || sudo -n rmdir "$D" 2>/dev/null
    [ ! -e "$D" ] && echo "deleted $D"
}
trap cleanup EXIT

for i in 1 2 3; do
    ss -ltnH "sport = :$((PORT+i))" | grep -q . && { echo "port $((PORT+i)) in use"; trap - EXIT; exit 1; }
done
# Without a mount the paths under mntA and mntB are ordinary local
# directories: every file call would run, and could pass, without EFS.
on_efs() { case $(findmnt -rn -o FSTYPE --mountpoint "$1" 2>/dev/null) in fuse*) return 0 ;; *) return 1 ;; esac; }
need_efs() { # A|B ...: end the gate unless each is an EFS mount right now
    local m
    for m in "$@"; do
        on_efs "$M/mnt$m" && continue
        echo "GATE FAIL: $M/mnt$m is not an EFS mount; stopping before any more file calls"
        exit 1
    done
}
rm -f "$M"/.efs-mnt?.lock 2>/dev/null # client.sh lock files of an earlier run
[ ! -e "$D" ] || [ -z "$(ls -A "$D")" ] || { echo "$D is not empty"; trap - EXIT; exit 1; }
mkdir -p "$D"/{n1,n2,n3,logs} "$M"/{mntA,mntB}
(cd "$REL" && sha256sum efsd efs-fuse efs-mgmt | sed 's/^/binary /')
# client.sh and stop_all fall back to a lazy unmount silently: record every one that succeeds.
mkdir -p "$D/shim"
for t in fusermount3 umount; do
    printf '#!/bin/sh\n"%s" "$@"; rc=$?\ncase " $* " in *" -uz "*|*" -l "*) [ $rc != 0 ] || echo "%s $*" >> "%s/logs/lazy" ;; esac\nexit $rc\n' \
        "$(command -v $t)" $t "$D" > "$D/shim/$t"
    chmod +x "$D/shim/$t"
done
PATH=$D/shim:$PATH
for i in 1 2 3; do
    # K33: the seed starts on its endpoint, members join it; ids come from the cluster.
    if [ $i = 1 ]; then node=("$ADDR:$((PORT+1))" "$D/n1")
        "$REL/efsd" --init-cluster "$ADDR:$((PORT+1))" "$D/n1" >> "$D/logs/efsd-n1.log" 2>&1  # K498: found once
    else node=(--join "$ADDR:$((PORT+1))" --listen "$ADDR:$((PORT+i))" "$D/n$i"); fi
    nohup "$REL/efsd" "${node[@]}" --quota 2G --discovery-port 0 >> "$D/logs/efsd-n$i.log" 2>&1 &
    echo $! > "$D/logs/n$i.pid"
    for t in $(seq 60); do grep -q listening "$D/logs/efsd-n$i.log" && break; sleep 0.5; done
done
ok=1
for t in $(seq 60); do
    [ "$(grep -l 'formed: 3 members' "$D"/logs/efsd-n{1,2,3}.log 2>/dev/null | wc -l)" = 3 ] && { ok=0; break; }
    sleep 1
done
check formed $ok
for m in A B; do
    (cd "$REL" && EFS_FUSE_LOG="$D/logs/fuse-$m.log" ./scripts/client.sh $ADDR:$((PORT+1)) "$M/mnt$m" > "$D/logs/client-$m.out" 2>&1)
    on_efs "$M/mnt$m"; rc=$?
    check "mount-$m" $rc "$M/mnt$m"
    [ $rc = 0 ] || tail -n 5 "$D/logs/client-$m.out"
    need_efs $m
done
UA=$(grep -o 'session uuid=[0-9a-f]* epoch=[0-9]*' "$D/logs/fuse-A.log" | tail -1)
UB=$(grep -o 'session uuid=[0-9a-f]* epoch=[0-9]*' "$D/logs/fuse-B.log" | tail -1)
[ -n "$UA" ] && [ -n "$UB" ] && [ "$UA" != "$UB" ]; check mount-sessions $? "A: $UA; B: $UB"
uuidA=$(echo "$UA" | sed 's/.*uuid=\([0-9a-f]*\).*/\1/')
out=$("$REL/efs-mgmt" raft-session $ADDR:$((PORT+1)) get "$uuidA" 2>&1)
echo "$out" | grep -q 'rc=0 .*epoch=1 state=1'; check session-active-at-mount $? "$out"

# Core POSIX suite on A while its session is live.
t0=$(date +%s)
python3 "$REL/tests/posix/posix_suite.py" "$M/mntA" --suite core --jobs "$POSIX_JOBS" \
    --results "$D/logs/posix-A.txt" > "$D/logs/posix-A.out" 2>&1
rc=$?
summary=$(tail -2 "$D/logs/posix-A.out" | tr '\n' ' ')
check posix-core-A $rc "$((($(date +%s)-t0)))s $summary"
[ $rc = 0 ] || grep -E 'FAIL' "$D/logs/posix-A.out" | head -20

# Fixtures on A before the fence: a file to write, rename, unlink and lock,
# and a reader that opens g now and reads it through that descriptor after
# the fence (an open lease taken before the fence; a new open() after it is
# itself a session mutation and fails).
need_efs A
mkdir -p "$M/mntA/k05" && echo before > "$M/mntA/k05/f" && echo keep > "$M/mntA/k05/g" &&
    echo idle > "$M/mntA/k05/h"
check fixtures-A $?
sync
python3 - "$M/mntA/k05/g" "$D/logs/reader.go" "$D/logs/reader.out" <<'EOP' &
import os, sys, time
fd = os.open(sys.argv[1], os.O_RDONLY)
open(sys.argv[3] + ".ready", "w").close()
while not os.path.exists(sys.argv[2]): time.sleep(0.1)
try: data = os.pread(fd, 64, 0); open(sys.argv[3], "w").write(repr(data))
except OSError as e: open(sys.argv[3], "w").write("ERR %s" % e)
EOP
READER=$!
for t in $(seq 100); do [ -e "$D/logs/reader.out.ready" ] && break; sleep 0.1; done

# Fence A's mount session (global barrier: BEGIN, FENCE_LOC+ACK every touched
# shard, FINISH). The command is what an operator runs for a dead client. It
# is idempotent and refuses (BUSY) a participant whose session row still has
# an unresolved transaction intent from recent work; repeat it, bounded.
fence_ok=1
for attempt in $(seq 12); do
    out=$(G0_TO=60 "$REL/efs-mgmt" raft-session $ADDR:$((PORT+1)) fence "$uuidA" 2>&1)
    if echo "$out" | grep -q 'status=0' && echo "$out" | grep -q 'epoch=2' && echo "$out" | grep -q 'state=1'; then
        fence_ok=0; break
    fi
    echo "fence attempt $attempt: $out"
    sleep 10
done
check fence-A $fence_ok "attempts=$attempt $out"

# Every mutation on A now fails EIO; metadata reads still work.
need_efs A
python3 - "$M/mntA/k05" <<'EOP'
import errno, fcntl, os, sys
d = sys.argv[1]
def expect_eio(name, fn):
    try:
        fn()
    except OSError as e:
        ok = e.errno == errno.EIO
        print("CHECK fenced-%s %s errno=%s" % (name, "PASS" if ok else "FAIL", errno.errorcode.get(e.errno, e.errno)))
        return ok
    print("CHECK fenced-%s FAIL succeeded" % name)
    return False
def write_sync():
    fd = os.open(os.path.join(d, "f"), os.O_WRONLY)
    try:
        os.write(fd, b"after-fence")
        os.fsync(fd)
    finally:
        try: os.close(fd)
        except OSError: pass
def flock():
    fd = os.open(os.path.join(d, "g"), os.O_RDONLY)
    try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally: os.close(fd)
results = [
    expect_eio("create", lambda: os.close(os.open(os.path.join(d, "new"), os.O_CREAT | os.O_WRONLY, 0o644))),
    expect_eio("mkdir", lambda: os.mkdir(os.path.join(d, "dir"))),
    expect_eio("rename", lambda: os.rename(os.path.join(d, "g"), os.path.join(d, "g2"))),
    expect_eio("unlink", lambda: os.unlink(os.path.join(d, "g"))),
    expect_eio("link", lambda: os.link(os.path.join(d, "g"), os.path.join(d, "g3"))),
    expect_eio("chmod", lambda: os.chmod(os.path.join(d, "g"), 0o600)),
    expect_eio("utime", lambda: os.utime(os.path.join(d, "g"), (1, 1))),
    expect_eio("truncate", lambda: os.truncate(os.path.join(d, "g"), 1)),
    expect_eio("setxattr", lambda: os.setxattr(os.path.join(d, "g"), "user.k05", b"x")),
    expect_eio("flock", flock),
    expect_eio("write-fsync", write_sync),
]
# h is held open by nobody: its first open needs a new open lease (I19).
results.append(expect_eio("open-new-lease", lambda: os.close(os.open(os.path.join(d, "h"), os.O_RDONLY))))
try:
    names = sorted(os.listdir(d))
    st = os.stat(os.path.join(d, "g"))
    ok = names == ["f", "g", "h"] and st.st_size == 5
    print("CHECK fenced-metadata-reads %s names=%s size(g)=%d" % ("PASS" if ok else "FAIL", names, st.st_size))
    results.append(ok)
except OSError as e:
    print("CHECK fenced-metadata-reads FAIL %s" % e)
    results.append(False)
sys.exit(0 if all(results) else 1)
EOP
[ $? = 0 ] || fails=$((fails+1))
touch "$D/logs/reader.go"; wait $READER
grep -q "Errno 5" "$D/logs/reader.out"; check fenced-read-open-fd-eio $? "$(cat "$D/logs/reader.out" 2>/dev/null)"
grep -q "session $uuidA epoch 1 fenced" "$D/logs/fuse-A.log"; check fence-latched-in-client-log $? "$(grep -m1 'fenced' "$D/logs/fuse-A.log")"

# B keeps working, and sees A's pre-fence state.
need_efs B
python3 - "$M/mntB/k05" <<'EOP'
import os, sys
d = sys.argv[1]
try:
    p = os.path.join(d, "fromB")
    with open(p, "w") as f:
        f.write("b-works\n"); f.flush(); os.fsync(f.fileno())
    os.mkdir(os.path.join(d, "dirB"))
    os.rename(p, os.path.join(d, "fromB2"))
    os.chmod(os.path.join(d, "fromB2"), 0o600)
    os.setxattr(os.path.join(d, "fromB2"), "user.k05", b"b")
    assert open(os.path.join(d, "fromB2")).read() == "b-works\n"
    assert open(os.path.join(d, "f")).read().startswith("before")
    os.unlink(os.path.join(d, "fromB2")); os.rmdir(os.path.join(d, "dirB"))
    print("CHECK peer-B-mutates PASS create/fsync/mkdir/rename/chmod/setxattr/unlink/rmdir")
except Exception as e:
    print("CHECK peer-B-mutates FAIL %r" % (e,)); sys.exit(1)
EOP
[ $? = 0 ] || fails=$((fails+1))
out=$("$REL/efs-mgmt" raft-session $ADDR:$((PORT+1)) get "$uuidA" 2>&1)
echo "$out" | grep -q 'rc=0 .*epoch=2 state=1'; check session-A-epoch-2 $? "$out"

# One call per fresh session: the first refusal latches a mount, so a second
# call on the same mount would be refused by the client and reach no member.
need_efs B
python3 - "$REL" "$D" "$M" "$ADDR:$((PORT+1))" <<'EOP'
import errno, fcntl, hashlib, os, re, stat, subprocess, sys, time
rel, D, M, ep = sys.argv[1:5]
A, B = M + "/mntA", M + "/mntB"
CONTROL = os.environ.get("K05_CONTROL") == "1"
other_gid = next((g for g in os.getgroups() if g != os.getgid()), os.getgid())

def code(fn):
    try:
        fn()
        return "ok"
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))

RW, RO, AP = os.O_RDWR, os.O_RDONLY, os.O_WRONLY | os.O_APPEND
# name: (file the descriptor is opened on before the fence, open flags, call(dir, fd))
CASES = {
    "create": (None, 0, lambda d, f: os.close(os.open(d + "/new", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))),
    "mkdir": (None, 0, lambda d, f: os.mkdir(d + "/new")),
    "mknod": (None, 0, lambda d, f: os.mknod(d + "/new", stat.S_IFREG | 0o644)),
    "symlink": (None, 0, lambda d, f: os.symlink("x", d + "/new")),
    "link": (None, 0, lambda d, f: os.link(d + "/src", d + "/new")),
    "unlink": (None, 0, lambda d, f: os.unlink(d + "/t")),
    "rmdir": (None, 0, lambda d, f: os.rmdir(d + "/rm")),
    "rename": (None, 0, lambda d, f: os.rename(d + "/t", d + "/new")),
    "rename-over": (None, 0, lambda d, f: os.rename(d + "/src", d + "/t")),
    "chmod": (None, 0, lambda d, f: os.chmod(d + "/t", 0o600)),
    "chmod-dir": (None, 0, lambda d, f: os.chmod(d + "/rm", 0o700)),
    "chown": (None, 0, lambda d, f: os.chown(d + "/t", -1, other_gid)),
    "utime": (None, 0, lambda d, f: os.utime(d + "/t", (1, 1))),
    "truncate": (None, 0, lambda d, f: os.truncate(d + "/t", 100)),
    "open-trunc": (None, 0, lambda d, f: os.close(os.open(d + "/t", os.O_WRONLY | os.O_TRUNC))),
    "setxattr": (None, 0, lambda d, f: os.setxattr(d + "/t", "user.k2", b"2")),
    "removexattr": (None, 0, lambda d, f: os.removexattr(d + "/t", "user.k")),
    "fchmod": ("t", RW, lambda d, f: os.fchmod(f, 0o600)),
    "fchmod-dir": ("rm", RO, lambda d, f: os.fchmod(f, 0o700)),
    "fchown": ("t", RW, lambda d, f: os.fchown(f, -1, other_gid)),
    "futime": ("t", RW, lambda d, f: os.utime(f, (1, 1))),
    "ftruncate": ("t", RW, lambda d, f: os.ftruncate(f, 100)),
    "posix_fallocate": ("t", RW, lambda d, f: os.posix_fallocate(f, 0, 1 << 20)),
    "fsetxattr": ("t", RW, lambda d, f: os.setxattr(f, "user.k2", b"2")),
    "fremovexattr": ("t", RW, lambda d, f: os.removexattr(f, "user.k")),
    "write-fsync": ("t", RW, None),
    "append-fsync": ("t", AP, None),
    "flock": ("t", RW, lambda d, f: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)),
    "setlk": ("t", RW, lambda d, f: fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB)),
    "mmap-msync": (None, 0, None),
}

# MAP_SHARED, mapped before the fence, stored into after it. Its own process: a failed page fault is a SIGBUS.
MAPPER = """
import errno, mmap, os, sys
def code(fn):
    try: fn(); return "ok"
    except OSError as e: return errno.errorcode.get(e.errno, str(e.errno))
fd = os.open(sys.argv[1], os.O_RDWR)
try: m = mmap.mmap(fd, 16384)
except OSError as e: print("mmap=" + errno.errorcode.get(e.errno, str(e.errno)), flush=True); sys.exit(0)
m[0:1]
print("mapped", flush=True)
sys.stdin.readline()
def store(): m[0:4096] = b"Z" * 4096
print("store=" + code(store), flush=True)
print("msync=" + code(m.flush), flush=True)
print("munmap=" + code(m.close), flush=True)
print("close=" + code(lambda: os.close(fd)), flush=True)
"""

def snap(d):
    out = {}
    for name in ["."] + sorted(os.listdir(d)):
        p = d + "/" + name
        st = os.lstat(p)
        row = [stat.S_IFMT(st.st_mode), st.st_mode & 0o7777, st.st_uid, st.st_gid, st.st_nlink, st.st_mtime_ns]
        if stat.S_ISREG(st.st_mode):
            with open(p, "rb") as f:
                row += [st.st_size, hashlib.md5(f.read()).hexdigest(), sorted(os.listxattr(p))]
        out[name] = row
    return out

def lock_probe(d, name):   # from B: "ok" = nobody holds the lock
    fd = os.open(d + "/t", os.O_RDWR)
    try:
        fn = fcntl.flock if name == "flock" else fcntl.lockf
        return code(lambda: fn(fd, fcntl.LOCK_EX | fcntl.LOCK_NB))
    finally:
        os.close(fd)

def client(log, *args):
    env = dict(os.environ, EFS_FUSE_LOG=log) if log else os.environ
    return subprocess.run(["./scripts/client.sh", *args], cwd=rel, env=env, capture_output=True, text=True, timeout=180)

fails, reach_count = 0, {}
only = os.environ.get("K05_CASES")
for name, (target, flags, call) in CASES.items():
    if only and name not in only.split(","):
        continue
    client(None, "stop", "--force-discard", A)
    log = "%s/logs/fuse-A-%s.log" % (D, name)
    r = client(log, ep, A)
    fs = subprocess.run(["findmnt", "-rn", "-o", "FSTYPE", "--mountpoint", A], capture_output=True, text=True).stdout
    if not fs.startswith("fuse"):
        print("CHECK call-%s FAIL mount A did not come up: %s" % (name, (r.stdout + r.stderr)[-300:]))
        sys.exit(1)   # no file call on a plain local directory
    da, db = "%s/k05c/%s" % (A, name), "%s/k05c/%s" % (B, name)
    os.makedirs(db + "/rm")
    for fname in ("t", "src"):
        with open(db + "/" + fname, "wb") as f:
            f.write(os.urandom(16384)); f.flush(); os.fsync(f.fileno())
    os.setxattr(db + "/t", "user.k", b"1")
    for n in ("t", "src", "rm", "new"):
        code(lambda: os.lstat(da + "/" + n))
    fd = os.open(da + "/" + target, flags) if target else None
    mapper, first = None, ""
    if name == "mmap-msync":
        mapper = subprocess.Popen([sys.executable, "-c", MAPPER, da + "/t"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        first = mapper.stdout.readline().strip()
    before = snap(db)
    uuid = re.search(r"session uuid=([0-9a-f]{32})", open(log).read()).group(1)
    latch = "session %s epoch 1 fenced" % uuid
    if not CONTROL:
        for attempt in range(12):
            out = subprocess.run([rel + "/efs-mgmt", "raft-session", ep, "fence", uuid], capture_output=True, text=True,
                                 env=dict(os.environ, G0_TO="60"), timeout=120).stdout
            if "status=0" in out and "epoch=2" in out and "state=1" in out:
                break
            print("fence attempt %d: %s" % (attempt + 1, out.strip()), flush=True)
            time.sleep(10)   # the fence is BUSY while a participant has an unresolved intent
        else:
            print("CHECK call-%s FAIL fence did not finish" % name)
            fails += 1
            continue
    was = latch in open(log).read()
    parts = ""
    if mapper:
        out = mapper.communicate("\n", timeout=120)[0]
        res = dict(x.split("=", 1) for x in (first + "\n" + out).split() if "=" in x)
        got = res.get("mmap") or res.get("msync") or "signal %d" % -mapper.returncode
        parts = "".join(" %s=%s" % kv for kv in res.items()) + " mapper-exit=%d" % mapper.returncode
    elif call:
        got = code(lambda: call(da, fd))
    else:
        w = code(lambda: os.pwrite(fd, b"Z" * 4096, 0) if flags == RW else os.write(fd, b"A" * 4096))
        y = code(lambda: os.fsync(fd))
        got = w if w != "ok" else y
        parts = " write=%s fsync=%s" % (w, y)
    now = latch in open(log).read()
    reach = "none(control)" if CONTROL else "client-only" if was else "server" if now else "no-latch-line"
    after = snap(db)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    held = lock_probe(db, name) if name in ("flock", "setlk") else None
    works = code(lambda: (os.close(os.open(db + "/b", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)), os.unlink(db + "/b")))
    if mapper and got == "ENODEV":
        # every open is direct I/O, so no mount maps a file shared: nothing to store into, fenced or not
        reach, ok = "no-mapping", not changed and works == "ok"
        label = "NOTRUN" if ok else "FAIL"
    elif CONTROL:
        label = None
        seen = held == "EAGAIN" if held else bool(changed) or (name in ("chown", "fchown") and other_gid == os.getgid())
        ok = got == "ok" and seen and works == "ok"
    else:
        label = None
        ok = got == "EIO" and not changed and held in (None, "ok") and works == "ok"
    fails += not ok
    reach_count[reach] = reach_count.get(reach, 0) + 1
    if fd is not None:
        parts += " close=%s" % code(lambda: os.close(fd))
    # a mapping that cannot be made is not a refused msync: NOTRUN, neither PASS nor FAIL
    head = "NOTRUN call-%s mmap(MAP_SHARED) refused:" % name if label == "NOTRUN" else (
        "CHECK call-%s %s" % (name, "PASS" if ok else "FAIL"))
    print("%s errno=%s reach=%s changed=%s%s B=%s%s" % (head, got, reach,
          changed, " B-lock=" + held if held else "", works, parts), flush=True)
print("calls: %d failed; reach %s; chown gid %d (own %d)" % (fails, reach_count, other_gid, os.getgid()))
sys.exit(1 if fails else 0)
EOP
[ $? = 0 ] || fails=$((fails+1))

if [ $fails = 0 ]; then echo "GATE PASS"; else echo "GATE FAIL ($fails)"; fi
exit $((fails != 0))
