#!/usr/bin/env python3
"""K516 red check: check_sockets.py SAMPLES MOUNT_HOST_IP MOUNTS [FROM TO] (times HH:MM:SS, as in sample-member.sh's
lines). Fails when any sample holds more than 64 sockets a mount from the mount host, whatever their state but
TIME-WAIT."""
import re
import sys

path, ip, mounts = sys.argv[1], sys.argv[2], int(sys.argv[3])
lo, hi = sys.argv[4:6] if len(sys.argv) > 5 else ("00:00:00", "99:99:99")
peak = {}
top = seen = 0
for line in open(path):
    if "threads=" not in line or not lo <= line[:8] <= hi:
        continue
    seen += 1
    by = {s: int(n) for s, n in re.findall(r"([A-Z][A-Z0-9-]+) %s=(\d+)" % re.escape(ip), line) if s != "TIME-WAIT"}
    if sum(by.values()) > top:
        top, peak = sum(by.values()), by
print("samples=%d peak=%d bound=%d %s" % (seen, top, 64 * mounts, peak))
sys.exit("no samples" if not seen else 1 if top > 64 * mounts else 0)
