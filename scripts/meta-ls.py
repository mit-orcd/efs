#!/usr/bin/env python3
"""List a quiet EFS directory via the management tool's text interface."""

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

MGMT = Path(__file__).resolve().parents[1] / "efs-mgmt"
PAGE = re.compile(
    rb"raft-readdir status=(\d+) count=(\d+) src=(\d+) done=([01]) "
    rb"cookie=([^\r\n]*) names=([^\r\n]*)\n?"
)


def parse_page(line):
    match = PAGE.fullmatch(line)
    if not match or line.count(b" names=") != 1:
        raise ValueError("unrecognized or ambiguous raft-readdir output")
    status, count, src, done, cookie, data = match.groups()
    if int(status):
        raise ValueError("raft-readdir status=%d" % int(status))
    # efs-mgmt prints comma-separated names without quoting.
    names = data.split(b",") if data else []
    if len(names) != int(count) or b"" in names:
        raise ValueError("ambiguous name or incorrect page count")
    return names, None if done == b"1" else (src, cookie)


def walk(fetch, emit):
    cursor = ()
    seen = set()
    distinct = set()
    entries = 0
    while cursor is not None:
        if cursor in seen:
            raise ValueError("repeated directory cursor")
        seen.add(cursor)
        names, cursor = parse_page(fetch(cursor))
        entries += len(names)
        distinct.update(names)
        if emit:
            for name in names:
                emit(name)
    return entries, len(distinct), len(seen)


def selftest():
    pages = {
        (): b"raft-readdir status=0 count=2 src=3 done=0 cookie=b names=a b,b\n",
        (b"3", b"b"): b"raft-readdir status=0 count=2 src=4 done=1 cookie= names=b,c\n",
    }
    listed = []
    if walk(pages.__getitem__, listed.append) != (4, 3, 2) or listed != [
        b"a b", b"b", b"b", b"c"
    ]:
        raise ValueError("two-page selftest failed")
    empty = b"raft-readdir status=0 count=0 src=1 done=1 cookie= names=\n"
    if walk(lambda _: empty, None) != (0, 0, 1):
        raise ValueError("empty page selftest failed")
    for bad in (pages[()], empty.replace(b"status=0", b"status=1"),
                pages[()].replace(b"a b", b"a,b")):
        try:
            walk(lambda _: bad, None)
        except ValueError:
            continue
        raise ValueError("accepted a bad page or a repeated cursor")
    print("PASS meta-ls: two pages, four entries, three distinct names")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--count", action="store_true", help="print totals instead of names")
    mode.add_argument("--selftest", action="store_true", help="test without a cluster")
    parser.add_argument("endpoint", nargs="?", help="member address:port")
    parser.add_argument("parent", nargs="?", type=int, help="directory inode")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    if not args.endpoint or args.parent is None or not 0 < args.parent < 2**64:
        parser.error("supply a member address:port and a positive directory inode")

    def fetch(cursor):
        return subprocess.check_output(
            [MGMT, "raft-readdir", args.endpoint, str(args.parent), *cursor], timeout=30
        )

    start = time.monotonic()
    emit = None if args.count else lambda name: sys.stdout.buffer.write(name + b"\n")
    entries, distinct, pages = walk(fetch, emit)
    if args.count:
        print(f"entries={entries} distinct={distinct} pages={pages} "
              f"seconds={time.monotonic() - start:.6f}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"meta-ls: {error}")
