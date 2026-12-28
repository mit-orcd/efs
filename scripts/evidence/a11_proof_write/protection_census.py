#!/usr/bin/env python3
"""Read the authoritative object map while a member is stopped."""
import argparse
import json
import os
import re
import subprocess

BASE = re.compile(r"^\s+ci=(\d+) nodes=(\d+),(\d+),(\d+) base_gen=\d+ obj_gen=(\d+)")
SPAN = re.compile(r"^\s+span off=\d+ len=\d+ gen=(\d+) seq=\d+ nodes=(\d+),(\d+),(\d+)")


def read_map(binary, endpoints, inode, chunks):
    env = os.environ | {"EFS_TRANSPORT": "tcp", "EFS_MGMT_CHUNKS": "256"}
    result = {}
    while len(result) < chunks:
        current = len(result)
        for endpoint in endpoints:
            response = subprocess.run(
                [binary, "raft-getchunks", endpoint, str(inode), str(current)],
                env=env, check=False, capture_output=True, text=True, timeout=12,
            )
            if response.returncode == 0 and response.stdout.startswith("raft-getchunks status=0 "):
                break
        else:
            raise IOError(f"no authoritative map beginning at chunk {current}")
        active = None
        for line in response.stdout.splitlines()[1:]:
            if match := BASE.match(line):
                chunk, a, b, c, generation = map(int, match.groups())
                if chunk != len(result):
                    raise ValueError(f"expected chunk {len(result)}, got {chunk}")
                active = []
                result[chunk] = active
                if generation or a or b or c:
                    active.append((generation, [a, b, c]))
            elif match := SPAN.match(line):
                generation, a, b, c = map(int, match.groups())
                if active is None:
                    raise ValueError("unexpected span without chunk row")
                active.append((generation, [a, b, c]))
            elif "packed" in line:
                raise ValueError("large stopped-member fixture unexpectedly packed")
        if len(result) <= current:
            raise IOError(f"no progress at chunk {current}")
    if len(result) != chunks or any(not row for row in result.values()):
        raise ValueError("incomplete object map")
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mgmt")
    ap.add_argument("inode", type=int)
    ap.add_argument("chunks", type=int)
    ap.add_argument("endpoints", nargs="+")
    args = ap.parse_args()
    print(json.dumps(read_map(args.mgmt, args.endpoints, args.inode, args.chunks), sort_keys=True))
