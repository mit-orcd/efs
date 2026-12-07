#!/usr/bin/env python3
"""K232, scratch trees only: probe.py TREE adds one stderr line for each refused session command (its code and leader
hint) and one for each retry pause taken inside a session command. first_touch.py counts both in the mount's log."""
import sys
from pathlib import Path

path = Path(sys.argv[1], 'src/client/inode_rpc.c')
text = path.read_text()
start = text.index('static int session_command_reply(')
end = text.index('\n}\n', start)
body = text[start:end]


def rep(old, new, count):
    global body
    assert body.count(old) == count, (old, body.count(old))
    body = body.replace(old, new)


rep('        if (reply.rc==EFS_ERR_NOT_PRIMARY) {\n', '''        if (reply.rc!=EFS_OK)
            fprintf(stderr,"probe-busy sub=%u group=%u nid=%u shard=%u rc=%d hint=%d attempt=%u\\n",
                command[1],body[0],(unsigned)nid,shard,(int)reply.rc,reply.leader_hint,attempt);
        if (reply.rc==EFS_ERR_NOT_PRIMARY) {
''', 1)
rep('rpc_writer_retry_pause(attempt)',
    '(fprintf(stderr,"probe-rpc session_command_reply attempt=%u\\n",attempt),rpc_writer_retry_pause(attempt))', 2)
path.write_text(text[:start] + body + text[end:])

text = path.read_text()
start = text.index('static int delegation_query(') if 'static int delegation_query(' in text else text.index('int delegation_query(')
old = '                rpc_retry_peer(shard, nid, &target, &skip, 0);\n                named_by = nid;\n'
at = text.index(old, start)
text = text[:at] + '                fprintf(stderr,"probe-deleg shard=%u nid=%u hint=%d attempt=%u\\n",shard,(unsigned)nid,out->leader_hint,attempt);\n' + text[at:]
path.write_text(text)
