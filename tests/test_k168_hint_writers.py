#!/usr/bin/env python3
"""K168: no raw peer pick reaches a client as a hint, and a new one cannot appear unnoticed.

A hint reaches a client through the fields `leader_hint` and `primary_id` (and `set_inode_rc(..., NOT_PRIMARY, id)`).
Their values come from: Raft's own view of a leader (may name a dead leader until the election ends), `host_hint_peer` /
`host_hint_leader` (members believed down are skipped), a hint relayed from another member's reply, or -1.
`host_pick_peer` and `host_fwd_leader_pick` choose a member to forward to and know nothing of liveness, so their
result must never be stored in either field. The rule, by function:
 1. every call of host_pick_peer / host_fwd_leader_pick is in a function listed below (a forward choice or a status line);
    a new caller fails here until its author classifies it and lists it;
 2. in those functions no store to `leader_hint` or `primary_id` takes its value from a variable named rid or peer.
EFS_RAFT_HOST_SOURCE=<old raft_host.c> is the negative control (the old query path must fail rule 1)."""
import re
import csrc
src = csrc.module('raft_host')
FORWARD = {  # function -> why it may call a raw pick
    'host_pick_peer': 'the pick itself', 'host_hint_peer': 'single-group: remembered leader, liveness checked after',
    'host_hint_leader': 'liveness checked', 'host_pack_object_remote': 'forward target',
    'host_propose_wait_idx_impl': 'argument of host_forward_refused', 'server_raft_host_status': 'status display of a retired group',
    'host_close_append_step': 'forward target', 'host_dir_migrate': 'forward target', 'host_expiry_delete': 'forward target',
    'host_fwd_append_holders': 'forward target', 'host_fwd_getchunks': 'forward target', 'host_fwd_lookup': 'forward target',
    'host_fwd_lookup_path': 'forward target', 'host_fwd_readdir': 'forward target', 'host_fwd_readlink': 'forward target',
    'host_fwd_report': 'forward target', 'host_inode_forward': 'forward target', 'host_recovery_scan_remote': 'forward target',
    'host_remote_cmd_impl': 'forward target', 'host_retained_create_forward': 'forward target',
    'server_raft_host_lane_bootstrap_rpc': 'forward target', 'server_raft_host_lane_writer_view': 'forward target',
    'server_raft_host_publication': 'forward target', 'server_raft_host_writer_view_reuse': 'forward target',
}
lines = src.split('\n')
cur, calls, stores = None, {}, {}
for i, l in enumerate(lines):
    m = re.match(r'^[A-Za-z_][\w \*]*[ \*](\w+)\(', l)
    if m and not l.rstrip().endswith(';') and not l.startswith(('if', 'for', 'while', 'return', 'else')):
        cur = m.group(1)
    for fn in ('host_pick_peer(', 'host_fwd_leader_pick('):
        if fn in l and not re.match(r'^static .*' + re.escape(fn), l):
            calls.setdefault(cur, []).append(i + 1)
    for m in re.finditer(r'(?:leader_hint|primary_id)\s*=\s*([^;=][^;]*);', l):
        stores.setdefault(cur, []).append((i + 1, m.group(1)))
for fn, at in calls.items():
    assert fn in FORWARD, ('a raw peer pick in a function that is not a listed forward choice', fn, at)
for fn in FORWARD:
    for at, rhs in stores.get(fn, []):
        assert not re.search(r'\b(rid|peer)\b', rhs), ('a raw pick stored as a hint', fn, at, rhs)
print('K168 hint writers: no raw peer pick reaches leader_hint or primary_id PASS')
