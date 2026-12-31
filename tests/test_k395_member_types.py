#!/usr/bin/env python3
"""K395: every request type a member sends on a member connection is in handler.c's member_request_type().

A type missing there is logged ("member-pool: unlisted request type=N"), and a suite run must print none. Source scan of
src/server: the types named at the sending calls, replies excluded. A new sender that takes the type in a variable
fails the second check until it is added to WRAPPERS or its call sites are covered here.
"""
import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
src = {p.name: re.sub(r'/\*.*?\*/', lambda m: '\n' * m[0].count('\n'), p.read_text(), flags=re.S)
       for p in sorted((root / 'src/server').glob('*.c'))}
h = src['handler.c']
a = h.index('static int member_request_type(')
listed = set(re.findall(r'case (EFS_MSG_\w+):', h[a:h.index('\n}\n', a)]))

SENDERS = r'\b(?:efs_conn_send_msg(?:_parts)?|efs_send_msg|host_inode_rpc_peer|host_inode_forward|sr_rpc)\s*\('
# asked over efs_fd_declare(), which declares a client: not a member connection
NOT_MEMBER = {'EFS_MSG_RAFT_STATUS'}
# the calls whose type is a variable: the two wrappers' own sends (their callers name the type) and handler replies
WRAPPERS = {('raft_host.c', 'req_type'), ('segment_rebuild.c', 'type'), ('handler.c', 'rtype'),
            ('handler.c', 'reply_type'), ('handler.c', 'other')}  # stamped_send (K664): replies

sent, variable = {}, set()
for name, s in src.items():
    for m in re.finditer(SENDERS, s):
        args = s[m.end():s.index(';', m.end()) if ';' in s[m.end():] else len(s)]
        args = args.split('{')[0]
        types = [t for t in re.findall(r'\bEFS_MSG_\w+', args) if not t.endswith(('_REPLY', '_ACK', '_MAX_LEN'))]
        for t in types:
            # A terminal reply, despite the missing _REPLY suffix. Keep checking requests of that name elsewhere.
            if t == 'EFS_MSG_MODE_REFUSED' and name == 'handler.c' and m[0].startswith('efs_conn_send_msg('):
                continue
            sent.setdefault(t, f'{name}:{s.count(chr(10), 0, m.start()) + 1}')
        second = re.match(r'[^,()]*(?:\([^()]*\))?[^,()]*,\s*([a-z]\w*)\s*,', args)
        if 'efs_conn_send_msg' in m[0] and second and not re.search(r'\bEFS_MSG_', args):
            variable.add((name, second[1]))

assert len(sent) > 30 and 'EFS_MSG_RAFT' in sent, f'the scan found {len(sent)} types: it no longer reads the senders'
missing = {t: at for t, at in sent.items() if t not in listed and t not in NOT_MEMBER}
assert not missing, f'sent by a member and not in member_request_type(): {missing}'
assert variable <= WRAPPERS, f'a send with the type in a variable that this unit does not follow: {variable - WRAPPERS}'
print(f'K395 member request types: all {len(sent)} sent types listed PASS')
