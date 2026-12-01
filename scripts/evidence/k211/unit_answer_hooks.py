#!/usr/bin/env python3
"""K211 measurement only, never committed to src/: efsd logs what host_pub_unit_commit holds when a unit's PREPAREs did
not all succeed: whether it may answer "aborted", whether the ABORT is recorded, and the submit's and the applies'
results. usage: unit_answer_hooks.py TREE, then make efsd."""
import sys
from pathlib import Path

path = Path(sys.argv[1]) / 'src/server/raft_host.c'
text = path.read_text()
anchor = '    if (raft_dbg_on() || (rc != EFS_OK && rc != EFS_ERR_BUSY))\n        efs_telemetry_log(0, "raft-host: publication unit '
assert text.count(anchor) == 1
path.write_text(text.replace(anchor, '''    if (rc != EFS_OK || verdict != EFS_OK)
        efs_telemetry_log(0, "k211-unit ino=%llu again=%d recorded=%d rc=%d verdict=%d\\n",
                          (unsigned long long)u->ino, again, recorded, rc, verdict);
''' + anchor))
