#!/usr/bin/env python3
"""K168: no raw peer pick reaches a client as a hint, whatever path the value takes.

A hint reaches a client through `leader_hint`, `primary_id`, a hint out-pointer (`*hint =`, `*leader_hint =`,
`*primary_id =`) and `set_inode_rc(..., EFS_ERR_NOT_PRIMARY, x)`. Those are the SINKS. The rule is on sinks, not on names:
 1. a raw pick (host_pick_probe / host_pick_peer / host_fwd_leader_pick: a forward target, no liveness) is only ever the right-hand side of
    an assignment to a plain variable (rid, peer, first, target, gs->leader), never an argument or a returned value, so it
    cannot travel into a sink through a helper argument;
 2. every sink takes its value from an allowlisted source: a constant none (-1, 0), a liveness-checked helper
    (host_hint_peer, host_hint_leader), Raft's own view (view/v/lag .leader, efs_raft_leader, host_halted_hint,
    host_reply_hint), a relayed reply field (rep/reply/result/authority/w/work), or a local variable in HINT_VARS;
 3. no HINT_VARS variable and no sink takes a value from a variable that holds a raw pick in the same function;
 4. the one helper that stores into a caller's pointer from a group (host_forward_refused) takes the group and computes the
    value itself with host_hint_leader.
Limits: names in IDENTS (peer, leader, primary, w->hint, ...) are trusted by name, so a membership scan stored into `peer`, or a raw pick
stored into a struct field not named above, would pass; a raw var passed inside an allowlisted function's arguments is only tracked by name.
A new writer fails here until its author classifies it (or changes the sink count asserted at the end). EFS_RAFT_HOST_SOURCE=<old raft_host.c> is the negative control."""
import re
import csrc
src = csrc.module('raft_host')
read_proof = csrc.module('read_proof')

# K236 adds six reply assignments in server_raft_host_submit. The proof
# and delegation-view wrong-group branches use host_hint_leader. The proof,
# recovery, view and termination-query exits use the local ReadIndex hint.
# K379 adds three in host_trunc_stamps_serve: host_hint_leader when not leader, the local -1 and the ReadIndex hint.
# K664 adds one: host_propose_impl's first look refuses with host_halted_hint, as its other refusals do.
EXPECTED = (262, 24, 12, 0)  # K625: +3, host_give_back_append's local `int hint = -1` (its ReadIndex) and the CLOSE handler's `out->leader_hint = hint` after it; +1 function with a raw pick, its forward `target`, never a hint. K652: +3, `*hint = hh` in host_k652_receipt_gone from its ReadIndex, and the hint out-pointer passed on to host_namespace_session_admit_after_group at its two receipt probes  # K121/K628: +2 local carriers, `int hint = -1` of host_stat_lane_above and of host_report_repack_epoch for their ReadIndex, never stored in a reply. K545: +2, both its one line, host_refuse_failed_store's `*hint = host_halted_hint(h, group)` (matched as a `*hint` sink and as a `hint` local); it names the view's leader, -1 for a retired replica or for self, never a raw pick. K546: +1 the `hint` of server_raft_host_inode_row_serve, filled by its ReadIndex and sent nowhere. (raft_host.c sinks, functions with raw picks, read_proof.c sinks, its raw picks); K372 claim 1: host_retained_abandon_forward answers NOT_PRIMARY by status (no hint sink) and walks the hosting peers in id order (no raw pick, K372 fix 6), so one sink fewer than the unforwarded seal; K372 (b) added three sinks: server_raft_host_retained_abandon's two constant-none NOT_PRIMARY answers (-1), and host_abandon_map's set_inode_rc(&out->rpc,rc,hint) where hint comes from host_abandon_seal, i.e. host_create_refuse's host_propose_wait (the same source as CREATE_RETAINED's answer, already allowlisted); K211 piece 2 added a local carrier, host_turn_retire's `int hint = -1` (never stored in a reply), and the turn redirect of server_raft_host_append: its hint is host_append_site's member (the group views' leader of both, else the lowest member voting in both, never a raw pick) and is dropped when host_peer_believed_down; K205 added the constant none of host_submit_self's out-of-memory reply; K165 added two local carriers: `pctx.base.hint = hint` (host_ug_pin_victim, copy of host_ug_pin's) and `int hint = -1` (the REPORT wrapper), neither is stored in a reply; K189 added one such local, host_aborted_busy's `hint = -1` for its ReadIndex (the answer it changes is BUSY, which carries no hint), and host_pub_unit_commit's `hh = -1` for its ReadIndex (its answers, REPORT_ABORTED and STALE, carry no hint) Merge e0516c81d (Dec 2, the append candidate) added two sinks: host_resolve_caught_up's `*hint = fast_hint` and one more in its single-append path; counted here by the coordinator at the landing after it, not classified by their author. K296 added two: the rights-holder query's not-leader exit (view.leader or host_hint_peer) and its ReadIndex hint. K283 added one local carrier, host_resolve_batch's `hint = -1` for its proposals and wait, never stored in a reply. K329 added one (a session question asked of a member that does not lead answers host_hint_leader) and removed two `*hint=reply.leader_hint` lines, two sinks each: the session owner's hint is no longer passed on to the client. K589 added one: the constant none (`hint=-1`) of a degraded mark whose forward this member's stop cut.
RAW = ('host_pick_probe', 'host_pick_peer', 'host_fwd_leader_pick')
RAW_VARS = {'rid', 'peer', 'first', 'target'}  # the variables a raw pick may be stored in (plus gs->leader, a status line)
HINT_VARS = {'hint', 'lid', 'hh', 'preferred'}  # locals holding a hint; each assignment to one is checked too
FUNCS = {'host_hint_peer', 'host_hint_leader', 'host_halted_hint', 'host_reply_hint', 'efs_raft_leader',
         'host_namespace_leader_hint', 'host_leader_hint', 'host_leader_cover_pick', 'host_report_primary_pick',
         'host_group_retired'}  # Raft's view, or checked helpers; host_group_retired is a predicate that only withholds the hint (K204 F1), it returns no peer
IDENTS = {'fast_hint',  # host_resolve_caught_up (merge e0516c81d, Dec 2): filled by host_try_single_append_inode from host_read_index, the group's ReadIndex answer
          'view', 'v', 'lag', 'rep', 'reply', 'result', 'authority', 'w', 'work', 'h', 'raft_id', 'has', 'leader', 'leader_hint',
          'primary_id', 'hint', 'lid', 'hh', 'preferred', 'primary', 'group', 'groups', 'both', 'need', 'rc', 'EFS_ERR_NOT_PRIMARY',
          'int', 'uint16_t', 'efs_node_id_t', 'peer', 'owner_hint', 'txn', 'coord_leader', 'r', 'EFS_OK', 'remote_hint', 'gate_hint', 'rhint'}  # peer: rule 3 forbids it where it holds a raw pick

def top(e):
    """e up to its first comma outside parentheses (`int hint=-1,rc,target;` declares three variables)."""
    d = 0
    for k, c in enumerate(e):
        d += c == '('
        d -= c == ')'
        if c == ',' and d == 0:
            return e[:k]
    return e


def scan(src):
    lines = src.split('\n')
    cur, raw_vars_of, sinks, raw_assigns = None, {}, [], []
    for i, l in enumerate(lines):
        m = re.match(r'^[A-Za-z_][\w \*]*[ \*](\w+)\(', l)
        if m and not l.rstrip().endswith(';') and not l.startswith(('if', 'for', 'while', 'return', 'else')):
            cur = m.group(1)
        code = re.sub(r'/\*.*?\*/', '', l)
        for fn in RAW:
            for m in re.finditer(re.escape(fn) + r'\(', code):
                if re.match(r'^static .*' + re.escape(fn), l):
                    continue
                pre = code[:m.start()]
                # the call must open the right-hand side of a plain assignment: `x = fn(`, `int x = fn(`, `x = c ? -1 : fn(`
                a = re.search(r'(\w+(?:->\w+)?)\s*=\s*(?:[^=;?]*\?[^:;]*:\s*)?$', pre)
                assert a and not re.search(r'[(,]\s*$', pre), ('a raw peer pick that is not the right-hand side of an assignment', cur, i + 1, l.strip())
                name = a.group(1)
                assert name in RAW_VARS or name == 'gs->leader', ('a raw peer pick stored in a variable not listed as a forward target', cur, i + 1, name)
                raw_vars_of.setdefault(cur, set()).add(name)
        for m in re.finditer(r'(?:\bleader_hint|\bprimary_id|\*hint|\*leader_hint|\*primary_id)\s*=\s*([^;=][^;]*);', code):
            sinks.append((cur, i + 1, m.group(1)))
        for m in re.finditer(r'set_inode_rc\([^;]*?EFS_ERR_NOT_PRIMARY,\s*([^;]+)\)\s*;', code):
            sinks.append((cur, i + 1, m.group(1)))
        for m in re.finditer(r'\b(' + '|'.join(HINT_VARS) + r')\s*=\s*([^;=][^;]*);', code):
            sinks.append((cur, i + 1, top(m.group(2))))  # a local that carries a hint to a sink is a sink too

    # The expiry policy/origin replies carry flag data in leader_hint when rc is OK (never a member id): not hints.
    DATA = {'p.enabled|(p.allow_clear<<1)', 'r.allow_clear'}


    def strip_args(e):
        """Replace every call's argument list by `()`: the arguments of an allowlisted source are its own business (rule 3 still sees them)."""
        out, d = '', 0
        for c in e:
            if c == '(' and not d:
                out += '('
            if d == 0 or c in '()' and d == 1 and c == ')':
                out += c if d == 0 or c == ')' else ''
            d += c == '('
            d -= c == ')'
        return out


    for fn, at, rhs in sinks:
        if re.sub(r'\s+', '', rhs) in DATA:
            continue
        bare = strip_args(rhs)
        for name in re.findall(r'[A-Za-z_]\w*', bare):
            assert name in FUNCS or name in IDENTS, ('a hint sink takes its value from a source that is not allowlisted', fn, at, rhs.strip(), name)
        for call in re.findall(r'([A-Za-z_]\w*)\s*\(', bare):
            assert call in FUNCS or call in ('int', 'uint16_t', 'efs_node_id_t'), ('a hint sink calls a function that is not allowlisted', fn, at, call)
        for name in raw_vars_of.get(fn, ()):
            assert not re.search(r'\b' + re.escape(name) + r'\b', rhs), ('a hint sink takes a raw pick variable', fn, at, rhs.strip(), name)
    return len(sinks), len(raw_vars_of)


# 4: the sink helper takes the group and computes the hint itself
fa = src.index('static int host_forward_refused(')
body = src[fa:src.index('\n}\n', fa)]
assert re.match(r'static int host_forward_refused\(struct efs_raft_host \*h, uint8_t group, int \*leader_hint\)', body), body[:120]
assert 'host_hint_leader(h, group)' in body, body
# Only these two raw wrappers may call the shared ranking function.
assert sorted(re.findall(r'^(?!static ).*host_pick_peer_from\(.*', src, re.M)) == sorted([
    '    return host_pick_peer_from(h, groups, ng, skip, NULL);',
    '    return host_pick_peer_from(h, &group, 1, skip, cursor);',
])
n_sinks, n_raw = scan(src)
rp_sinks, rp_raw = scan(read_proof)
# A new sink changes these counts: classify it (allowlist, or a fix), then update the numbers.
assert (n_sinks, n_raw, rp_sinks, rp_raw) == EXPECTED, ('the set of hint sinks changed: classify the new one, then update EXPECTED', (n_sinks, n_raw, rp_sinks, rp_raw))
print('K168 hint writers: no raw peer pick reaches leader_hint or primary_id PASS (%d sinks, %d functions with raw picks; read_proof %d sinks)' % (n_sinks, n_raw, rp_sinks))
