#!/usr/bin/env python3
"""python3 mute_heartbeat.py <tree>: in a copy of the tree, a member stops answering heartbeat probes while the file
named by its K205_MUTE environment variable exists. It serves everything else, so the others mark a live member down.

Evidence runs only (mistaken_mark.py); not for a commit to src/.
"""
import sys
from pathlib import Path

path = Path(sys.argv[1]) / 'src/server/handler.c'
text = path.read_text()
old = '''        case EFS_MSG_HEARTBEAT: {
            efs_conn_send_msg(conn, EFS_MSG_HEARTBEAT_ACK, NULL, 0);
'''
assert text.count(old) == 1, old
path.write_text(text.replace(old, '''        case EFS_MSG_HEARTBEAT: {
            const char *mute = getenv("K205_MUTE");
            if (!mute || access(mute, F_OK) != 0)
                efs_conn_send_msg(conn, EFS_MSG_HEARTBEAT_ACK, NULL, 0);
'''))
print('muted', path)
