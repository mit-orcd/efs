"""Cross-check the two summary tables. No live cluster or raw captures needed."""
import csv
from collections import defaultdict
from math import isclose
from pathlib import Path
from statistics import median
import sys


def grouped(path):
    groups = defaultdict(list)
    with path.open(newline="") as source:
        for row in csv.DictReader(source):
            groups[row["case"]].append(row)
    return groups


def check(folder):
    writes = grouped(folder / "writes.csv")
    members = grouped(folder / "members.csv")
    assert writes.keys() == members.keys() and len(writes) == 11
    print("Case                GB/s     PUTs  guard µs   guard s    2 GB/s")
    for case, group in sorted(writes.items()):
        assert sorted(int(w["rep"]) for w in group) == [1, 2, 3]
        kib = int(case.split("-")[0])
        total = 0
        rates = []
        for w in group:
            assert int(w["KiB"]) == kib
            assert w["leader"] == "fcstor007" and w["client"] == "fcstor003"
            assert int(w["files"]) == 16 and len(bytes.fromhex(w["checksum"])) == 32
            assert int(w["pauses"]) == 0 and w["failed"] == "[0, 0, 0]"
            uploads = int(w["body_count"])
            assert uploads == int(w["attempts"])
            expected = 8192 * 1024 // kib
            assert int(w["expected_chunks"]) == expected
            assert uploads == expected if kib < 2048 else uploads > expected
            total += uploads
            phase = float(w["ior_MiBs"])
            assert abs(phase * float(w["ior_seconds"]) - 8192) < 0.3
            wall = float(w["wall_MiBs"])
            assert wall < phase
            rates.append(wall * 2**20 / 1e9)
            assert isclose(float(w["decimal_GBs"]), rates[-1], abs_tol=0.000051)
        servers = members[case]
        assert len(servers) == 3
        assert {s["member"] for s in servers} == {"fcstor007", "fcstor008", "fcstor005"}
        for s in servers:
            assert int(s["count"]) == total and int(s["errors"]) == 0
            assert int(s["fragment_bytes"]) == total * kib * 512
            hold = float(s["guard_seconds"])
            assert abs(1e6 * hold / total - float(s["guard_us"])) < 0.002
            assert 0 < float(s["store_us"]) < float(s["guard_us"])
            assert hold < sum(float(w["ior_seconds"]) for w in group)
        slow = max(servers, key=lambda s: float(s["guard_seconds"]))
        verdict = "PASS" if min(rates) >= 2 else "FAIL" if max(rates) < 2 else "MIXED"
        print(f"{case:18} {median(rates):5.3f} {total:8d} "
              f"{float(slow['guard_us']):9.1f} {float(slow['guard_seconds']):9.2f} {verdict:>9}")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("Run with Python assertions enabled.")
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent)
