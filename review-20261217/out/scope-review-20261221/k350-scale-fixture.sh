set -euo pipefail
mountpoint -q /data1
test -w /data1/efs
test "$(findmnt -n -o FSTYPE /data1)" = xfs
run=k350-sol-space-677-scale
root=/data1/efs/runs/$run
ev="$HOME/orcd/scratch/efs/$run-$(hostname -s)"
mkdir -p /data1/efs/runs "$HOME/orcd/scratch/efs"
mkdir "$ev" "$root"
cat > "$ev/measure.py" <<'PY'
import json
import os
import pathlib
import re
import stat
import subprocess
import sys
import time

root = pathlib.Path(sys.argv[1]).resolve(strict=True)
assert root.parent == pathlib.Path("/data1/efs/runs")
assert root.name == "k350-sol-space-677-scale"
evidence = pathlib.Path(__file__).parent
device = subprocess.check_output(["findmnt", "-n", "-o", "SOURCE", "/data1"], text=True).strip()
geometry = subprocess.check_output(["xfs_info", "/data1"], text=True)
print(device, geometry, sep="\n", flush=True)
block = int(re.search(r"bsize=(\d+)", geometry).group(1))
stripe = block * int(re.search(r"sunit=(\d+)\s+swidth=", geometry).group(1))
assert block == 4096 and stripe == int(sys.argv[2])

def snapshot(label):
    stat = os.statvfs(root)
    print(json.dumps(dict(snapshot=label, total=stat.f_blocks*stat.f_frsize,
                          free=stat.f_bfree*stat.f_frsize,
                          available=stat.f_bavail*stat.f_frsize)), flush=True)
    with (evidence / (label + ".extents")).open("x") as output:
        for command in (["xfs_spaceman", "-c", "freesp", "/data1"],
                        ["xfs_db", "-r", "-c", "freesp", device]):
            print(command, file=output, flush=True)
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, timeout=30)
            print(result.stdout, "rc =", result.returncode, file=output, flush=True)
            if result.returncode == 0 and re.search(r"\bextents\b", result.stdout):
                break

capacity = os.statvfs(root)
if capacity.f_bavail * block < 256 * 1024**3 or capacity.f_favail < 2_000_000:
    raise RuntimeError("scale fixture needs 256 GiB and two million free inodes")

data = bytes(65536)
count = 200000
for mix, lengths in (("uniform", list(range(1, 17))),
                     ("small", [1]*8 + [2]*4 + [4]*2 + [8, 16])):
    for rounding in (block, stripe):
        label = f"{mix}-{rounding}"
        directory = root / label
        directory.mkdir()
        assert directory.resolve(strict=True).parent == root
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        target = directory.stat()
        opened = os.fstat(fd)
        assert (target.st_dev, target.st_ino) == (opened.st_dev, opened.st_ino)
        active = []
        serial = 0
        cumulative_written = 0

        def write_one(size):
            global serial, cumulative_written
            name = f"{serial:07d}"
            serial += 1
            physical = ((size + rounding - 1) // rounding) * rounding
            handle = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
            try:
                written = os.write(handle, data[:physical])
                if written != physical:
                    raise RuntimeError(f"short write: {directory / name}")
                os.fdatasync(handle)
                identity = os.fstat(handle)
            finally:
                os.close(handle)
            current = os.stat(name, dir_fd=fd, follow_symlinks=False)
            assert (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino)
            cumulative_written += written
            return (size, name, current.st_dev, current.st_ino, current.st_blocks * 512)

        def summarize(point):
            stored = sum(entry[4] for entry in active)
            payload = sum(entry[0] for entry in active)
            print(json.dumps(dict(case=label, point=point, files=len(active), stored=stored,
                                  payload=payload, padding=stored-payload,
                                  cumulative_written=cumulative_written)), flush=True)
            snapshot(label + "-" + point)

        try:
            snapshot(label + "-before")
            start = time.monotonic()
            for index in range(count):
                active.append(write_one(lengths[index % len(lengths)] * block))
                if (index + 1) % 50000 == 0:
                    print(f"{label} fill {index + 1}/{count}", flush=True)
            os.fsync(fd)
            summarize("full")
            for round_number in range(1, 6):
                # Group the own-file list by size so alternating entries preserve the mix.
                active.sort()
                selected = active[1::2]
                assert len(selected) == count // 2
                print(f"Unlink verification: {directory} count={len(selected)} round={round_number}", flush=True)
                assert directory.resolve(strict=True).parent == root
                with (evidence / f"{label}-round{round_number}.unlink.jsonl").open("x") as manifest:
                    for size, name, device_id, inode, _ in selected:
                        manifest.write(json.dumps([name, device_id, inode]) + "\n")
                for size, name, device_id, inode, _ in selected:
                    current = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    assert stat.S_ISREG(current.st_mode) and current.st_nlink == 1
                    assert (current.st_dev, current.st_ino) == (device_id, inode)
                    os.unlink(name, dir_fd=fd)
                os.fsync(fd)
                active = active[::2]
                summarize(f"round{round_number}-deleted")
                # Spread each refill over the original mixture instead of batching by size.
                for index in range(len(selected)):
                    active.append(write_one(lengths[index % len(lengths)] * block))
                os.fsync(fd)
                assert len(active) == count
                summarize(f"round{round_number}-refilled")
            end = time.monotonic()
            print(json.dumps(dict(case=label, control_seconds=end-start)), flush=True)
            snapshot(label + "-control-start")
            time.sleep(end-start)
            snapshot(label + "-control-end")
        finally:
            os.close(fd)

PY
expected=16384
if [[ $(hostname -s) == node9900 ]]; then expected=32768; fi
screen -dmS "$run" bash -c 'python3 "$1/measure.py" "$2" "$3" > "$1/measure.log" 2>&1; echo "$?" > "$1/measure.rc"' _ "$ev" "$root" "$expected"
printf '%s\n' "$root" "$ev"
