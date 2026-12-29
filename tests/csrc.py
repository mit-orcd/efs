#!/usr/bin/env python3
"""One place that says which C source files a splice-style test reads.

Many tests cut functions and structs out of a module's source with
`s.index('static int name(')` and compile a program around them. They read
the module through `module(name)` so that splitting a source file into a
directory later changes only the MODULES table below.

Tests use first-match `str.index`, so the concatenation order is part of the
contract: a later split must keep each function's first occurrence unique
and keep a definition before the text that is searched for after it.

An environment variable per module replaces the file list with one path
(an unchanged-source negative control, or a copy of the source). A test with
its own historical variable name passes it as `env`.
"""
import os
from pathlib import Path

root = Path(__file__).resolve().parents[1]

# module name -> (override environment variable, source files in order)
MODULES = {
    'raft_host': ('EFS_RAFT_HOST_SOURCE', ['src/server/raft_host.c']),
    'group_view': ('EFS_GROUP_VIEW_SOURCE', ['src/server/group_view.h', 'src/server/group_view_impl.h', 'src/server/group_view.c']),
    'read_proof': ('EFS_READ_PROOF_SOURCE', ['src/server/read_proof.h', 'src/server/read_proof_impl.h', 'src/server/read_proof.c']),
    'efs_fuse': ('EFS_FUSE_SOURCE', [
        'src/client/efs_fuse/support.c',
        'src/client/efs_fuse/find_res.c',
        'src/client/efs_fuse/getattr.c',
        'src/client/efs_fuse/open.c',
        'src/client/efs_fuse/writeback.c',
        'src/client/efs_fuse/append.c',
        'src/client/efs_fuse/write.c',
        'src/client/efs_fuse/namespace.c',
        'src/client/efs_fuse/release.c',
        'src/client/efs_fuse/plock_init.c',
        'src/client/efs_fuse/lookup.c',
        'src/client/efs_fuse/ll_run.c',
        'src/client/efs_fuse/main.c',
        'src/client/efs_fuse/fuse_internal.h',
        'src/client/efs_fuse/support.h',
        'src/client/efs_fuse/find_res.h',
        'src/client/efs_fuse/getattr.h',
        'src/client/efs_fuse/open.h',
        'src/client/efs_fuse/writeback.h',
        'src/client/efs_fuse/append.h',
        'src/client/efs_fuse/write.h',
        'src/client/efs_fuse/namespace.h',
        'src/client/efs_fuse/release.h',
        'src/client/efs_fuse/plock_init.h',
        'src/client/efs_fuse/lookup.h',
        'src/client/efs_fuse/ll_run.h',
    ]),
    'write': ('EFS_WRITE_SOURCE', ['src/client/write.c', 'src/client/put_window.c']),
    'meta_apply': ('EFS_META_SOURCE', [
        'src/meta/meta_apply/rows.c',
        'src/meta/meta_apply/lookup.c',
        'src/meta/meta_apply/init.c',
        'src/meta/meta_apply/create.c',
        'src/meta/meta_apply/xattr.c',
        'src/meta/meta_apply/namespace.c',
        'src/meta/meta_apply/readdir.c',
        'src/meta/meta_apply/reclaim.c',
        'src/meta/meta_apply/gc.c',
        'src/meta/meta_apply/publish.c',
        'src/meta/meta_apply/pub_stage.c',
        'src/meta/meta_apply/lanes.c',
        'src/meta/meta_apply/mtime.c',
        'src/meta/meta_apply/sweep.c',
        'src/meta/meta_apply/attr.c',
        'src/meta/meta_apply/append.c',
        'src/meta/meta_apply/chunk.c',
        'src/meta/meta_apply/check.c',
        'src/meta/meta_apply/pack.c',
        'src/meta/meta_apply/tsweep.c',
        'src/meta/meta_apply/apply_internal.h',
        'src/meta/meta_apply/rows.h',
        'src/meta/meta_apply/lookup.h',
        'src/meta/meta_apply/init.h',
        'src/meta/meta_apply/xattr.h',
        'src/meta/meta_apply/namespace.h',
        'src/meta/meta_apply/gc.h',
        'src/meta/meta_apply/publish.h',
        'src/meta/meta_apply/pub_stage.h',
        'src/meta/meta_apply/lanes.h',
        'src/meta/meta_apply/sweep.h',
        'src/meta/meta_apply/attr.h',
        'src/meta/meta_apply/append.h',
        'src/meta/meta_apply/tsweep.h',
    ]),
}


def report_resend_rule(s):
    """host_report_resendable and the frame lengths it reads, cut from raft_host.c for a slice test."""
    names = ('HOST_PUBLISH_LEN', 'HOST_REPORT_PREFIX_LEN', 'HOST_PUB_F_TICKETED', 'HOST_PUB_F_REJECT_GONE',
             'HOST_REPORT_TICKET_LEN', 'HOST_REPORT_REC_LEN')
    out = '\n'  # the slice before may end at a closing brace
    for name in names:
        a = s.index('#define ' + name + ' ')
        b = s.index('\n', a)
        while s[b - 1] == '\\':
            b = s.index('\n', b + 1)
        out += '#ifndef ' + name + '\n' + s[a:b] + '\n#endif\n'
    a = s.index('static int host_report_resendable(')
    return out + s[a:s.index('\n}', a) + 2] + '\n'


def module(name, env=None):
    var, files = MODULES[name]
    override = os.environ.get(env or var)
    paths = [Path(override)] if override else [root / f for f in files]
    return ''.join(p.read_text() for p in paths)


def hblock(name, start, end='\n', env=None):
    """Text from `start` through `end` in the module's headers (the `.h` entries,
    searched in order): a type a splice needs when its slice used to contain
    that type's definition. Empty when an override file replaces the module (it
    still holds the type inline)."""
    var, files = MODULES[name]
    if os.environ.get(env or var):
        return ''
    h = ''.join((root / f).read_text() for f in files if f.endswith('.h'))
    a = h.index(start)
    return h[a:h.index(end, a) + len(end)]


def upto(text, marker):
    """Index where the declaration containing `marker` starts, so a slice that
    ends before a function also stops before its `static ` when it has one."""
    i = text.index(marker)
    return i - 7 if text[i - 7:i] == 'static ' else i


if __name__ == '__main__':
    import tempfile
    for key in {v for v, _ in MODULES.values()} | {'EFS_CSRC_TEST'}:
        os.environ.pop(key, None)
    for name, (var, files) in MODULES.items():
        assert module(name) == ''.join((root / f).read_text() for f in files), name
    with tempfile.TemporaryDirectory() as d:
        alt = Path(d) / 'alt.c'
        alt.write_text('int alt;\n')
        os.environ['EFS_RAFT_HOST_SOURCE'] = str(alt)
        assert module('raft_host') == 'int alt;\n'
        assert module('efs_fuse') != 'int alt;\n'
        os.environ['EFS_CSRC_TEST'] = str(alt)
        assert module('write', 'EFS_CSRC_TEST') == 'int alt;\n'
    assert upto('a static int f(', 'int f(') == 2 and upto('a int f(', 'int f(') == 2
    print('csrc self-check ok')


def group_view_header():
    """Task V3/V6: the product text of the group view declarations from the first
    #define of src/server/group_view.h (constants, the caller's structs, the
    prototypes) up to its include of group_view_impl.h, then the text of
    group_view_impl.h from its first macro (representation, inline bodies), without
    the include lines and guards, so a splice test compiles the real owner
    declarations against stub core getters."""
    s = module('group_view')
    a = s.index('#define GROUP_VIEW_NGROUPS')
    i = s.index('#include "group_view_impl.h"', a)
    j = s.index('#define V_LOAD', i)
    return s[a:i] + s[j:s.index('\n#endif', j)] + '\n'


def forward_decls():
    """K205: the wait and cut constants, struct server_peer_arm, struct host_leader_wait and struct
    host_fwd with its thread variable, which host_rpc_submit uses; the harness defines the functions."""
    a_h = (root / 'src/server/server_internal.h').read_text()
    v = module('group_view')
    r = module('raft_host')

    def struct(text, name):
        a = text.index('struct %s {' % name)
        return text[a:text.index('\n};', a) + 4]

    h = module('group_view')
    d = h.index('#define HOST_WAIT_NO_GROUP')
    defines = h[d:h.index('\n', h.index('#define HOST_CUT_MISS')) + 1]

    b = r.index('struct host_fwd {')
    end = 'static __thread struct host_fwd *host_submit_fwd;\n'
    return (defines + struct(a_h, 'server_peer_arm') + struct(v, 'host_leader_wait') +
            r[b:r.index(end, b) + len(end)])


def inode_peer():
    """K205: host_inode_rpc_peer with the product helpers it calls, over a leader wait that never cuts. The
    harness declares struct efs_raft_host with a struct group_views gv, struct efs_conn with an fd, and the
    pool functions."""
    r = module('raft_host')

    def func(sig):
        a = r.index(sig)
        return r[a:r.index('\n}', a) + 3]
    return ('#include <stdint.h>\n' + forward_decls().split('struct host_fwd {')[0] + r"""
static void host_leader_wait_begin(struct host_leader_wait *w,struct group_views *gv,uint8_t g)
{*w=(struct host_leader_wait){.gv=gv,.group=g,.fd=-1,.target=-1};}
static int host_leader_wait_arm(int fd,void *wait){(void)fd;(void)wait;return 0;}
static void host_leader_wait_disarm(void *wait){(void)wait;}
static struct efs_conn *server_peer_conn_get_armed(const char *h,uint16_t p,const struct server_peer_arm *ar)
{(void)ar;return server_peer_conn_get(h,p);}
#define efs_telemetry_log(...) ((void)0)
static int host_submit_stopped; /* K268: this member is not stopping */
static int host_reply_wait(struct efs_conn *c,const char *h,uint16_t p,int ms){(void)c;(void)h;(void)p;(void)ms;return 0;}
""" + func('static int host_inode_resendable(') + func('static void host_inode_peer_done(') +
            func('static int host_inode_rpc_peer('))


def group_view_func(name):
    """The body of one non-inline function of src/server/group_view.c."""
    s = module('group_view')
    a = s.index('\n' + 'void ' + name + '(', s.index('#include "group_view.h"')) + 1
    body = s[a:s.index('\n}', a) + 2]
    if name == 'host_publish_view':  # with the K205 waiter cut it calls
        cut = ''
        for sig in ('static int leader_moved(', 'static void wait_cut(', 'static void leader_waits_cut('):
            a = s.index(sig)
            cut += s[a:s.index('\n}', a) + 2] + '\n'
        body = '#include <sys/socket.h>\n' + cut + body
    return body


def command_cohort(s, *, forward_prepare_fixture=False):
    """Slice cohort code. Isolate the forward-batch dependency in unrelated tests."""
    start = s.index('#define HOST_CMD_COHORT_MAX')
    end = s.index('/* DECIDE COMMIT at the coordinator', start)
    body = s[start:end]
    if not forward_prepare_fixture and 'host_cohort_group_prepare' in body:
        body += """
static int host_cohort_group_prepare(struct host_command_cohort *c,
                                     unsigned first, unsigned *merged, int *hint)
{
    (void)c; (void)first; (void)merged; (void)hint;
    return EFS_OK;
}
"""
    return body


def forward_prepare(s):
    """command_cohort() with the real K290 merge, the batch builder it calls and what they use. A source without the
    merge (devel before K290) gives the same slice without it, so a forwarded-proposal count can fail there."""
    def cut(head):
        a = s.index(head)
        return s[a:s.index('\n}\n', a) + 3]
    a = s.index('#define HOST_TXN_BATCH_BYTES')
    stub = 'int efs_meta_pin_stamped(const uint8_t *a, const uint8_t *b, uint32_t n) { (void)a; (void)b; (void)n; return 0; }\n'
    out = (stub + cut('static int host_prepare_resendable(') + command_cohort(s, forward_prepare_fixture=True)
           + s[a:s.index('static int host_txn_commit_ex(', a)])
    if 'static int host_cohort_group_prepare(' in s:
        at = s.index('static int host_cohort_group_prepare(', s.index('/* Forward only a same-transaction'))
        out += cut('const uint8_t *server_raft_host_prepare_txid(') + s[at:s.index('\n}\n', at) + 3]
    return out


# For a harness with forward_prepare(): it defines assert and struct host_idx_ref first.
FORWARD_STUBS = r'''
#define HOST_NGROUPS 2
static unsigned preps,fwds,refuse_fwd,gseq[3];  /* PREPAREs proposed (a batch counts its members); forwarded proposals */
/* a stub PREPARE: the real header (tag, kind, txid, no participants, so never resendable), the harness's bytes at +19 */
static uint8_t *stub_header(uint8_t *out,int kind,const struct efs_txid *t){
 memset(out,0,32);out[0]=EFS_MD_CMD_PREPARE;out[1]=(uint8_t)kind;memcpy(out+2,t->bytes,16);return out+19;}
/* the PREPAREs of one proposal: the command, or the members of a TXN_BATCH (only to a group led elsewhere) */
static unsigned stub_members(const uint8_t *cmd,uint32_t n,int follower,const uint8_t **one,uint32_t *len){
 if(cmd[0]!=EFS_MD_CMD_TXN_BATCH){assert(cmd[0]==EFS_MD_CMD_PREPARE);one[0]=cmd;len[0]=n;return 1;}
 unsigned count=(unsigned)cmd[2]<<8|cmd[3],at=4;assert(follower && cmd[1]==EFS_MD_CMD_PREPARE && count>=2 && count<=8);
 for(unsigned i=0;i<count;i++){len[i]=(unsigned)cmd[at]<<8|cmd[at+1];one[i]=cmd+at+2;at+=2+len[i];
  assert(one[i][0]==EFS_MD_CMD_PREPARE);}
 assert(at==n);return count;}
/* the log entries a wait covers: a batch has one reference per member, all with its index */
static unsigned stub_entries(const struct host_idx_ref *refs,int n){
 unsigned entries=0;
 for(int i=0;i<n;i++){int first=1;for(int j=0;j<i;j++)if(refs[j].idx==refs[i].idx)first=0;entries+=first;}
 return entries;}
'''
