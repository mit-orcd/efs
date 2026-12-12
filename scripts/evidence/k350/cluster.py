#!/usr/bin/env python3
"""K350 recipe (d): three efsd members with their stores on the image, create/delete cycles on a mount.

  cluster.py SRC_TREE WORK MOUNT   (EFS_STORE_ROOT names the stores' parent on the image)
Runs `bash -c 'point LABEL'` (exported by run.sh) after each cycle.
"""
import concurrent.futures, os, random, subprocess, sys, time

src, work, mnt = sys.argv[1:]
sys.path.insert(0, f'{src}/tests/faults')
import harness as h  # noqa: E402

CYCLES, PER, LIVE = (int(os.environ.get(k, v)) for k, v in (('CYCLES', 12), ('PER', 2000), ('LIVE', 6000)))


class Member(h.Server):
    def argv(self):
        a = super().argv()
        a[a.index('--quota') + 1] = '1700M'
        return a


env = h.fixture_env()
ports = h.pick_ports(3)
seed = f'127.0.0.1:{ports[0]}'
os.makedirs(work, exist_ok=True)
servers = [Member(i + 1, p, f"{os.environ['EFS_STORE_ROOT']}/s{i + 1}", seed if i else None,
                  f'{src}/efsd', log_path=f'{work}/s{i + 1}.log') for i, p in enumerate(ports)]
fuse = None
try:
    for s in servers:
        s.start()
    for s in servers:
        s.wait_banner()
    deadline = time.monotonic() + 60
    while 'Cluster nodes (3)' not in h.run_cmd([f'{src}/efs-mgmt', 'status', seed], 20, env)[1]:
        assert time.monotonic() < deadline, 'three members never joined'
        time.sleep(.2)
    while h.run_cmd([f'{src}/efs-mgmt', 'raft-mkfs', seed], 20, env)[0]:
        assert time.monotonic() < deadline, 'raft-mkfs failed'
        time.sleep(.2)
    fuse = h.track(subprocess.Popen([f'{src}/efs-fuse', seed, mnt, '-f'], env=env,
                                    stdout=open(f'{work}/fuse.log', 'ab'), stderr=subprocess.STDOUT))
    while not h.is_fuse(mnt):
        assert fuse.poll() is None and time.monotonic() < deadline, 'mount failed'
        time.sleep(.1)
    rng, live, n = random.Random(1), [], 0
    big, buf = os.urandom(128 * 1024), os.urandom(28 * 1024)
    for cycle in range(1, CYCLES + 1):
        t0 = time.monotonic()
        d = f'{mnt}/c{cycle}'
        os.mkdir(d)

        def create(i, size):
            # one in four is a small file, the rest one 2+1 chunk (64 KiB fragments)
            with open(f'{d}/{i}', 'wb') as f:
                f.write(big if i % 4 else buf[:size])

        with concurrent.futures.ThreadPoolExecutor(32) as pool:
            list(pool.map(create, range(PER), [rng.randrange(1, 8) * 4096 for _ in range(PER)]))
        live += [f'{d}/{i}' for i in range(PER)]
        rate = PER / (time.monotonic() - t0)
        rng.shuffle(live)
        drop = max(0, len(live) - LIVE) or len(live) // 4
        for p in live[:drop]:
            os.unlink(p)
        del live[:drop]
        time.sleep(10)  # deletes are reclaimed in the background
        print(f'cycle={cycle} created={PER} files_per_s={rate:.0f} live={len(live)}', flush=True)
        subprocess.run(['bash', '-c', f'point cycle{cycle}'], check=True)
    out = subprocess.run(f"find {os.environ['EFS_STORE_ROOT']}/s1 -type f -printf '%s\\n' | sort -n | uniq -c | sort -rn | head -6",
                         shell=True, capture_output=True, text=True).stdout
    print('member 1 store files (count size):', ' '.join(out.split()))
except BaseException:
    for s in servers:
        if os.path.exists(s.log_path):
            print(open(s.log_path, errors='replace').read()[-800:], file=sys.stderr)
    raise
finally:
    if fuse:
        subprocess.run(['fusermount3', '-uz', mnt], check=False)
        h.kill_owned_one(fuse)
    for s in servers:
        s.stop()
