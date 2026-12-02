#!/usr/bin/env python3
"""K190 C step 2, review finding 1: after a wave the K211 new-id right (`again`) is gone.

A REPORT whose sets are all in sets may be answered REPORT_ABORTED (the client resends it under a NEW id) only by its
first set: files already committed by an earlier wave of the same REPORT would be published a second time. The wave's
fast/failed exit in host_pub_units_publish must clear `again` before it continues with the next set. A source-order check:
a REPORT with a wave followed by a lone set is not reachable on purpose, because the client splits an unmount drain into
several REPORTs of varying size (a 49-file drain gave waves of 38, 16+18 and 8+25 sets, the rest one by one).
"""
from pathlib import Path
import re

src = (Path(__file__).resolve().parents[1] / 'src/server/raft_host.c').read_text()
a = src.index('static int host_pub_units_publish(')
body = src[a:src.index('\n}\n', a)]
m = re.search(r'if \(fast \|\| wrc != EFS_OK\) \{(.*?)\n                    continue;', body, re.S)
assert m, 'the wave exit moved: update this check'
assert re.search(r'^\s*again = 0;', m.group(1), re.M), 'a wave leaves the new-id right set for the next set of the REPORT'
assert re.search(r'int again = staged == count;', body)
# the one-set path clears it as well, after its first use
assert re.search(r'host_pub_unit_commit\(h, u, nset, session, pubid, again, hint\)[^;]*;\s*again = 0;', body, re.S)
print('K190 wave again: the wave exit clears the new-id right, as the first one-set commit does PASS')
