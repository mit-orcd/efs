#!/usr/bin/env python3
"""W127-W131: an unsupported or malformed entry is never applied as success.

Compiles the production host_apply (with the incompatible-group state) over a
real on-disk KV LSM. Dispatch is a controlled stand-in that writes one row
inside the apply scope, so the test sees exactly what the scope commits.
Decoder slices (DIR, TXN) and the dispatch fall-through are checked too.
Not covered here: the Raft core retry loop and service refusal on a running
host (proposal/read gates are checked by source shape only).
"""
from fixture_work import fixture_work
from sanitize_env import libefs  # K416: the libefs.a this harness links
from sanitize_env import cflags  # a sanitized libefs.a needs the flags here too
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
s = csrc.module('raft_host')
def function(head):
    # The definition, not a forward declaration: skip matches whose
    # signature ends in ';' before any '{'.
    a = s.index(head)
    while s.find(';', a) < s.find('{', a):
        a = s.index(head, a + 1)
    b = s.index('\n}', a) + 2
    return s[a:b]
lens = ''.join('#define %s %s\n' % (n, re.search(r'^#define %s +(\S+)' % n, s, re.M).group(1))
               for n in ('HOST_LOCK_LEN', 'HOST_DIR_LEN', 'HOST_SESS_HDR_LEN'))
# Dispatch must end in the unsupported verdict, and reserved/retired tags too.
dispatch = function('static int host_apply_dispatch(')
assert dispatch.rstrip().endswith('return EFS_ERR_UNSUPPORTED;\n}'), dispatch[-200:]
assert 'if(EFS_MD_CMD_IS_RESERVED(cmd[0]))\n        return EFS_ERR_UNSUPPORTED;' in dispatch
# K136: APPEND_RSV's apply read every lane and decision row of both groups from the local KV (members could answer with
# different offsets). The tag is retired: refused before the log (EFS_MD_CMD_IS_RETIRED), no dispatch arm, no reader.
assert 'APPEND_RSV' not in dispatch
assert 'host_apply_coord' not in s and 'apply_append_rsv_cmd(struct efs_raft_host' not in s
for f in (root / 'src/server').rglob('*.[ch]'):
    t = f.read_text()
    assert not re.search(r'\[0\]\s*=\s*EFS_MD_CMD_APPEND_RSV', t), f'{f} proposes APPEND_RSV'
# K136 site 3: UNLINK and RMDIR answer BUSY, before any meta apply, when the name left the entry's group after the leader's gate.
for kind in ('unlink', 'rmdir'):
    fn = function('static int apply_%s_cmd(' % kind)
    assert 'uint8_t group)' in fn.split('{', 1)[0], kind
    if kind == 'unlink':
        chk = fn.index('efs_meta_apply_name_in_group(h->kv, parent, name, group)')
        assert chk < fn.index('efs_meta_apply_unlink_admitted(') and 'EFS_ERR_BUSY' in fn[chk:chk + 120], kind
    else:
        # RMDIR now validates the victim and its used lanes in the metadata
        # group entry point, before any victim read. The real linked fixture
        # below exercises the same name-placement refusal through this call.
        assert 'efs_meta_apply_rmdir_group_admitted(h->kv, parent, name, now,' in fn
        assert 'unlink_cmd_opid(cmd, clen, nl, &q), group, admitted)' in fn
        assert 'efs_meta_apply_rmdir_op(' not in fn
    # K138: the immutable admission shard is validated before any metadata read.
    assert fn.index('remove_admitted(cmd, nl, group, &admitted)') < fn.index('efs_meta_apply_'), kind
    assert 'apply_%s_cmd(h, cmd, clen, index, group)' % kind in dispatch, kind
# K136 N5: a UTIMENS home entry (no lane bits) is refused when its inode shard is not the applying group's.
ut = function('static int apply_utimens_cmd(')
assert 'if (!u.lane_bits && efs_raft_shard_group(efs_kv_inode_shard(ino)) != group)\n        return EFS_ERR_INVAL;' in ut
assert ut.index('EFS_ERR_INVAL') < ut.index('efs_session_accept(') < ut.index('efs_meta_apply_utimens(')
# Proposals and reads of an incompatible group are refused.
body = function('static int host_propose_impl(')
gate = body[body.index('if (host_group_incompatible(h, group))'):]
gate = gate[:gate.index('\n    }')]
assert 'host_halted_hint(h, group)' in gate and 'return EFS_ERR_NOT_PRIMARY;' in gate
# Reads: the owner asks the host's gate (read_proof_host_gate: incompatible group, halted hint) at entry and on every pass.
rp = csrc.module('read_proof')
body = rp[rp.index('static int host_read_index_admitted('):]
body = body[:body.index('\n}')]
assert body.count('read_proof_host_gate(rp->rp_host, group, &gate_hint)') == 2
assert body.count('if (leader_hint) *leader_hint = gate_hint;\n        return EFS_ERR_NOT_PRIMARY;') + body.count('if (leader_hint) *leader_hint = gate_hint;\n            return EFS_ERR_NOT_PRIMARY;') == 2
gatefn = function('int read_proof_host_gate(')
assert 'host_group_incompatible(h, group)' in gatefn and '*hint = host_halted_hint(h, group);' in gatefn

code = '#define EFS_FAULTS 0\n#define HOST_APPLY_RC_RING 16\n#define HOST_APPLY_RC_MASK 15\n' + lens + r'''
#include "efs/metrics.h"
#include "efs/kv.h"
#include "efs/kv_lsm.h"
#include "efs/meta_cmd.h"
#include "efs/meta_apply.h"
void fail_batch(struct efs_kv *);
#include "efs/txn.h"
#include "../src/server/apply_ring.h"
#include "efs/protocol.h" /* EFS_HALT_REBUILD_WHY */
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdarg.h>
__attribute__((weak)) void efs_telemetry_log(int critical, const char *format, ...) {
    (void)critical; va_list ap; va_start(ap, format); vfprintf(stderr, format, ap); va_end(ap);
}
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#define EFS_RAFT_LEADER 1
#define APPLY_LOG(...) ((void)0)
#define WP_APPLY 0
struct efs_raft {int role,campaign,stepped;};
struct efs_raft_host;
struct host_group {
    uint8_t group;int import_block,import_dirty,kv_incomplete,incompatible,damaged_row;
    uint32_t damaged_key_len;uint8_t damaged_key[EFS_KV_KEY_MAX];
    uint64_t incompat_index,incompat_term;uint32_t incompat_len;uint8_t incompat_tag,incompat_sub;
    int halt_txn;uint32_t halt_shard;struct efs_txid halt_txid;
    uint64_t rows_index;
    struct efs_raft *r;struct efs_raft_host *host;struct efs_arc_slot arc[HOST_APPLY_RC_RING];
};
struct efs_raft_host {struct efs_kv *kv;int snap_batch;uint64_t apply_extra,obs_apply_cnt,obs_apply_cycle_us,apply_progress;uint32_t full_shard;struct efs_txid full_txid;};
static void host_set_halt(struct host_group *g,int why){g->halt_txn=why;} /* the rule: test_k545_halted_member */
static void host_store_damaged(struct host_group *g,int why){g->damaged_row=2;g->halt_txn=why;}
static const char *host_store_why(const struct efs_raft_host *h){(void)h;return EFS_HALT_REBUILD_WHY;} /* the choice: test_wal_failed_halt */
static int write_prof_on(void){return 0;}
static uint64_t wprof_now(void){return 0;}
static void wprof_add(int k,uint64_t v){(void)k;(void)v;}
static int raft_obs_on(void){return 0;}
static uint64_t now_us_(void){return 0;}
static void efs_raft_allow_campaign(struct efs_raft *r,int on){r->campaign=on;}
static void efs_raft_step_down(struct efs_raft *r){r->stepped++;}
static void wr64be(uint8_t *p,uint64_t v){for(int i=7;i>=0;i--){p[i]=(uint8_t)v;v>>=8;}}
static void host_clear_incomplete(struct host_group *g){g->kv_incomplete=0;}static void host_rec_apply_end(struct efs_raft_host*h,int went_in){(void)h;(void)went_in;}static void host_beat_progress(struct efs_raft_host*h){(void)h;}
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}

static int verdict,dispatched;
static int host_apply_dispatch(struct efs_raft_host *h,uint64_t index,uint64_t term,uint8_t group,
                               const uint8_t *cmd,uint32_t clen){
    (void)term;(void)group;(void)cmd;(void)clen;dispatched++;
    uint8_t key[3]={0x10,0,(uint8_t)index},value[1]={1};
    struct efs_kv_item put={EFS_KV_PUT,key,3,value,1};
    assert(!efs_kv_batch(h->kv,&put,1)); /* a side effect inside the scope */
    efs_meta_gc_pending_note(1, 1); /* visible hint beside the staged row */
    return verdict;
}
''' + function('static void host_kv_cursor(') + '\n' + function('static void host_note_verdict(') + '\n' + function('static void host_mark_incompatible(') + '\n' \
    + function('static int host_apply(void *app') + r'''
static int has(struct efs_kv *kv,const uint8_t *key,uint32_t kl){uint8_t v[32];uint32_t vl=sizeof(v);return efs_kv_get(kv,key,kl,v,&vl)==EFS_OK;}
static int row(struct efs_kv *kv,uint64_t index){uint8_t key[3]={0x10,0,(uint8_t)index};return has(kv,key,3);}
static int cursor_at(struct efs_kv *kv,uint8_t group,uint64_t index){
    uint8_t key[7],want[16],v[16];uint32_t vl=sizeof(v);host_kv_cursor(group,index,key,want);
    return efs_kv_get(kv,key,7,v,&vl)==EFS_OK && vl==16 && !memcmp(v,want,16);
}
int main(int argc,char **argv){
    (void)argc;
    struct efs_kv_lsm_cfg cfg={EFS_KV_LSM_NOSYNC,0,4,0};
    struct efs_kv *kv=efs_kv_lsm_open(argv[1],&cfg);assert(kv);
    struct efs_raft r={EFS_RAFT_LEADER,1,0};
    struct efs_raft_host h={.kv=kv};struct host_group g={.group=2,.r=&r,.host=&h};
    uint8_t create[64]={EFS_MD_CMD_CREATE},unknown[8]={200};
    /* An applied entry commits its row and the cursor. */
    verdict=EFS_OK;assert(host_apply(&g,1,7,create,40)==EFS_OK && row(kv,1) && cursor_at(kv,2,1));
    /* CREATE's verdicts normally become OK; an unsupported one must not. */
    verdict=EFS_ERR_UNSUPPORTED;
    assert(host_apply(&g,2,7,create,40)==EFS_ERR_UNSUPPORTED);
    assert(efs_meta_gc_pending_peek(1)==-1);
    assert(!row(kv,2) && cursor_at(kv,2,1)); /* scope aborted, cursor unchanged */
    assert(g.incompatible && g.incompat_index==2 && g.incompat_term==7 && g.incompat_tag==EFS_MD_CMD_CREATE);
    assert(!r.campaign && r.stepped==1);
    /* Sticky: the retried index (and any later one) is never dispatched. */
    int before=dispatched;verdict=EFS_OK;
    assert(host_apply(&g,2,7,create,40)==EFS_ERR_UNSUPPORTED && dispatched==before);
    assert(host_apply(&g,3,7,unknown,8)==EFS_ERR_UNSUPPORTED && dispatched==before && !row(kv,3));
    /* Restart: nothing of the refused entry became durable. */
    efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(argv[1],&cfg);assert(kv);
    assert(row(kv,1) && !row(kv,2) && cursor_at(kv,2,1) && !cursor_at(kv,2,2));
    /* Another group on the same KV still applies. */
    struct efs_raft r2={EFS_RAFT_LEADER,1,0};h.kv=kv;
    struct host_group g0={.group=0,.r=&r2,.host=&h};
    verdict=EFS_OK;assert(host_apply(&g0,1,3,create,40)==EFS_OK && cursor_at(kv,0,1));
    /* Infrastructure errors abort even partially staged effects. The old
     * command-specific retry list omitted these ordinary metadata commands.
     * Restart must still see the previous cursor; retry then applies once. */
    unsigned tags[]={EFS_MD_CMD_SETATTR,EFS_MD_CMD_XATTR,EFS_MD_CMD_UNLINK,
                     EFS_MD_CMD_UTIMENS,EFS_MD_CMD_RMDIR,EFS_MD_CMD_TRUNCATE};
    int failures[]={EFS_ERR_IO,EFS_ERR_NOMEM};
    uint64_t at=2;
    for(unsigned t=0;t<sizeof(tags)/sizeof(tags[0]);t++) {
        create[0]=(uint8_t)tags[t];
        for(unsigned f=0;f<sizeof(failures)/sizeof(failures[0]);f++) {
            verdict=failures[f];
            /* EIO the store did not mark reaches raft as the rows verdict; the entry is not applied either way. */
            assert(host_apply(&g0,at,3,create,40)==verdict);
            assert(!row(kv,at) && cursor_at(kv,0,at-1) && !g0.incompatible);
            efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(argv[1],&cfg);assert(kv);
            h.kv=kv;
            assert(!row(kv,at) && cursor_at(kv,0,at-1));
            verdict=EFS_OK;
            assert(host_apply(&g0,at,3,create,40)==EFS_OK && row(kv,at) && cursor_at(kv,0,at));
            at++;
        }
    }
    /* A normalized business refusal still commits staged effects/cursor;
     * only a real scope abort or failed commit resets the hints. */
    efs_meta_gc_pending_invalidate(1);
    efs_meta_gc_pending_begin(1);efs_meta_gc_pending_derived(1,0);
    create[0]=EFS_MD_CMD_CREATE;verdict=EFS_ERR_STALE;
    assert(!host_apply(&g0,at,3,create,40) && row(kv,at) && cursor_at(kv,0,at));
    assert(efs_meta_gc_pending_peek(1)>0);at++;
    verdict=EFS_OK;fail_batch(kv);
    assert(host_apply(&g0,at,3,create,40)==EFS_ERR_IO && !row(kv,at));
    assert(cursor_at(kv,0,at-1) && efs_meta_gc_pending_peek(1)==-1);
    /* W131: no KV engine is refused, never consumed; a no-op still applies. */
    struct efs_raft_host none={0};struct host_group gn={.group=0,.r=&r2,.host=&none};
    before=dispatched;assert(host_apply(&gn,5,3,create,40)==EFS_ERR_IO && dispatched==before);
    assert(host_apply(&g0,2,3,create,0)==EFS_OK);
    efs_kv_lsm_close(kv);
    puts("apply unsupported: aborted scope, unchanged cursor after restart, sticky incompatible group, other group progresses, missing engine refused PASS");
    return 0;
}
'''
# D173: the same production host_apply behind the real metadata-only guard and batch frame check, replaying a log.
guard = dispatch[dispatch.index('if (h->s->member_mode == EFS_MEMBER_MODE_METADATA'):dispatch.index('if (!cmd || !clen)')]
propose = function('static int host_propose_impl(')
assert -1 < propose.find('metadata_only_command_refused(cmd, clen)') < propose.find('host_tag_refused(group, cmd, clen)')
halt = code[:code.index('int main(int argc')]
for old, new in (
        ('struct efs_raft_host {struct efs_kv *kv;',
         '#include "../src/server/metadata_only.h"\n#include "../src/server/member_store.h"\nstruct member {uint32_t member_mode;};\n'
         'struct efs_raft_host {struct member *s;struct efs_kv *kv;'),
        ('static int verdict,dispatched;\n',
         ''.join(re.search(x, (root / 'include/efs/raft.h').read_text(), re.M | re.S).group(0) + '\n' for x in (
             r'^#define EFS_RAFT_GROUP_SHARD +[^\n]*', r'^#define EFS_RAFT_GROUP_SHARD2 +[^\n]*',
             r'^static inline uint8_t efs_raft_shard_group\(.*?^}')) +
         'static uint32_t rd32be(const uint8_t *p){uint32_t v=0;for(int i=0;i<4;i++)v=v<<8|p[i];return v;}\n'
         '#define HOST_RETIRE_LEN %s\n' % re.search(r'^#define HOST_RETIRE_LEN +(.*)$', s, re.M).group(1)
         + function('static uint32_t txn_batch_shard(') + '\n' + function('static int txn_batch_frame_check(const uint8_t *cmd, uint32_t clen, uint8_t group,') + '\n'
         'static int verdict,dispatched;\n'),
        ('(void)term;(void)group;(void)cmd;(void)clen;dispatched++;',
         '(void)term;dispatched++;\n' + guard +
         'int foreign;if(cmd[0]==EFS_MD_CMD_TXN_BATCH && txn_batch_frame_check(cmd,clen,group,&foreign))return EFS_ERR_UNSUPPORTED;')):
    assert halt.count(old) == 1, old
    halt = halt.replace(old, new)
halt += r'''
int main(int argc,char **argv){
    (void)argc;
    struct efs_kv_lsm_cfg cfg={EFS_KV_LSM_NOSYNC,0,4,0};
    struct member meta={EFS_MEMBER_MODE_METADATA};
    uint8_t create[64]={EFS_MD_CMD_CREATE};
    uint8_t report[8]={EFS_MD_CMD_REPORT_PUBLISH};
    /* A PREPARE batch of one chunk-row PREPARE, and a DECIDE batch that carries the refused command. */
    uint8_t prepare[4+2*31]={EFS_MD_CMD_TXN_BATCH,EFS_MD_CMD_PREPARE,0,2};
    for(int i=0;i<2;i++){uint8_t *e=prepare+4+31*i;e[1]=31;e+=2;
        e[0]=EFS_MD_CMD_PREPARE;e[1]=EFS_TXN_EXCL;e[18]=1;e[24]=3;e[27]=EFS_KV_KIND_CHUNK;}
    uint8_t mixed[4+2*10]={EFS_MD_CMD_TXN_BATCH,EFS_MD_CMD_DECIDE,0,2, 0,8,EFS_MD_CMD_REPORT_PUBLISH};
    mixed[15]=8;mixed[16]=EFS_MD_CMD_REPORT_PUBLISH;
    int foreign;
    /* Propose: the predicate refuses the first; the frame check behind it refuses the second. */
    assert(metadata_only_command_refused(prepare,sizeof(prepare)));
    assert(!metadata_only_command_refused(mixed,sizeof(mixed)) && txn_batch_frame_check(mixed,sizeof(mixed),0,&foreign));
    const uint8_t *bad[]={report,prepare,mixed};uint32_t len[]={sizeof(report),sizeof(prepare),sizeof(mixed)};
    for(int c=0;c<3;c++){
        char dir[4096];snprintf(dir,sizeof(dir),"%s%d",argv[1],c);
        struct efs_kv *kv=efs_kv_lsm_open(dir,&cfg);assert(kv);
        struct efs_raft r={EFS_RAFT_LEADER,1,0};
        struct efs_raft_host h={.s=&meta,.kv=kv};struct host_group g={.group=0,.r=&r,.host=&h};
        verdict=EFS_OK;
        assert(host_apply(&g,1,1,create,40)==EFS_OK);
        assert(host_apply(&g,2,1,bad[c],len[c])==EFS_ERR_UNSUPPORTED);
        assert(host_apply(&g,3,1,create,40)==EFS_ERR_UNSUPPORTED);
        assert(g.incompatible && g.incompat_index==2 && row(kv,1) && !row(kv,2) && !row(kv,3) && cursor_at(kv,0,1));
        /* Restart: the replay from the cursor meets the same entry and halts again. */
        efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,&cfg);assert(kv);h.kv=kv;g.incompatible=0;
        assert(host_apply(&g,2,1,bad[c],len[c])==EFS_ERR_UNSUPPORTED && cursor_at(kv,0,1));
        efs_kv_lsm_close(kv);
    }
    puts("apply D173: a metadata-only member halts on a refused command, alone or batched, and again on replay PASS");
    return 0;
}
'''
with fixture_work(prefix='efs-apply-d173-') as d:
    d = Path(d)
    (d/'halt.c').write_text(halt)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-D_GNU_SOURCE', '-I'+str(root/'include'), '-I'+str(root/'src/common'),
                   str(d/'halt.c'), libefs(), '-pthread', '-lm', '-ldl', '-o', str(d/'halt')], check=True)
    run = subprocess.run([str(d/'halt'), str(d/'kv')], check=True, timeout=60, stderr=subprocess.PIPE, text=True)
    lines = [l for l in run.stderr.splitlines() if 'INCOMPATIBLE' in l]
    assert len(lines) == 6 and 'index=2' in lines[0], run.stderr
    print(lines[0])

# K136 site 3 residue (behaviour): the UNLINK/RMDIR apply meets a directory that left LOCAL after the leader's gate.
# The real apply functions and the real meta apply on a memory KV: a name whose hashed key is in the OTHER group answers BUSY
# and its dentry bytes are untouched, also under an EXCL intent on that key (the reviewer's demo), right after
# efs_meta_dir_begin_split (before the migration) and after it; a name in the entry's own group still unlinks.
nsprog = '#define HOST_OPID_TRAILER 0\n' + r"""
#include "efs/common.h"
#include "efs/dir_layout.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include "efs/meta_cmd.h"
#include "efs/raft.h"
#include "efs/txn.h"
#include "efs/session.h"
#include <assert.h>
#include <stdarg.h>
#include <sys/stat.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
__attribute__((weak)) void efs_telemetry_log(int critical, const char *format, ...) { (void)critical; (void)format; }
#define APPLY_LOG(...) ((void)0)
struct efs_raft_host {struct efs_kv *kv;};
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}
static uint32_t rd32be(const uint8_t *p){uint32_t v=0;for(int i=0;i<4;i++)v=v<<8|p[i];return v;}
static const struct efs_opid_req *unlink_cmd_opid(const uint8_t *c, uint32_t n, uint8_t nl, struct efs_opid_req *q)
{ (void)c; (void)n; (void)nl; (void)q; return NULL; }
""" + function('static int remove_admitted(') + '\n' + function('static int apply_unlink_cmd(') + '\n' + function('static int apply_rmdir_cmd(') + r"""
#define T0 1000000000000000000ull
static const struct efs_meta_attrs at = {1000, 1000, T0};
static const char *pick(efs_ino_t parent, int same)
{
    static char buf[32];
    for (int i = 0; i < 4096; i++) {
        snprintf(buf, sizeof buf, "n%d-%d", same, i);
        uint32_t h = efs_kv_dentry_shard(parent, buf, EFS_META_LAYOUT_HASHED);
        if (h != efs_kv_inode_shard(parent) &&
            (efs_raft_shard_group(h) == efs_raft_shard_group(efs_kv_inode_shard(parent))) == same)
            return buf;
    }
    return NULL;
}
static uint32_t pack(uint8_t *c, uint8_t tag, efs_ino_t parent, const char *nm)
{
    uint32_t nl = (uint32_t)strlen(nm);
    memset(c, 0, 128);
    c[0] = tag;
    for (int i = 0; i < 8; i++) c[1 + i] = (uint8_t)(parent >> (56 - 8 * i));
    c[17] = (uint8_t)nl;
    memcpy(c + 18, nm, nl);
    uint32_t admitted = efs_kv_inode_shard(parent);
    for (int i = 0; i < 4; i++) c[18 + nl + i] = (uint8_t)(admitted >> (24 - 8 * i));
    c[18 + nl + 4] = 1;                                 /* K138 encoding version */
    return 18 + nl + EFS_OPID_UUID_LEN + 4;
}
int main(void)
{
    for (int dir = 0; dir < 2; dir++)
    for (int same = 0; same < 2; same++)
    for (int stage = 0; stage < 2; stage++) {          /* 0: right after begin_split, 1: after the migration */
        struct efs_kv *kv = efs_kv_mem_create();
        struct efs_raft_host h = {kv};
        struct efs_meta_row prow;
        struct efs_txn_parts parts = {.n = 1};
        struct efs_txid t = {{0xd8}};
        uint8_t hk[EFS_KV_KEY_MAX], hv[EFS_META_DENT_BYTES], now_v[EFS_META_DENT_BYTES], c[128];
        uint32_t hl = 0, hvl = sizeof hv, nvl = sizeof now_v, n;
        efs_ino_t ino = 0, parent = EFS_ROOT_INO;
        uint8_t pg = efs_raft_shard_group(efs_kv_inode_shard(parent));
        const char *nm = pick(parent, same);
        int rc;

        assert(nm && efs_meta_apply_init(kv, T0) == EFS_OK);
        assert((dir ? efs_meta_apply_mkdir(kv, &at, parent, S_IFDIR | 0755, nm, &ino)
                    : efs_meta_apply_create_file(kv, &at, parent, S_IFREG | 0644, nm, &ino)) == EFS_OK);
        assert(efs_meta_dir_begin_split(kv, parent) == EFS_OK);
        if (stage)
            while (efs_meta_dir_migrate_one(kv, parent) == EFS_OK)
                ;
        assert(efs_meta_apply_get_inode(kv, parent, &prow) == EFS_OK && prow.layout != EFS_META_LAYOUT_LOCAL);
        /* the predicate agrees with the shard the layout gives the name, in both stages */
        assert(efs_meta_apply_name_in_group(kv, parent, nm, pg) ==
               (efs_raft_shard_group(efs_kv_dentry_shard(parent, nm, prow.layout)) == pg));
        n = pack(c, dir ? EFS_MD_CMD_RMDIR : EFS_MD_CMD_UNLINK, parent, nm);
        if (!same && stage) {
            uint32_t hsh = efs_kv_dentry_shard(parent, nm, EFS_META_LAYOUT_HASHED);
            parts.shard[0] = hsh;
            assert(efs_kv_key_dentry(hsh, parent, nm, hk, &hl) == EFS_OK && efs_kv_get(kv, hk, hl, hv, &hvl) == EFS_OK);
            assert(efs_txn_prepare_excl_value(kv, &t, &parts, hk, hl, hv, hvl, EFS_TXN_DEL, NULL, 0) == EFS_OK);
        }
        /* K138: an unversioned entry and a foreign-group admission fail closed, before any read */
        c[18 + strlen(nm) + 4] = 0;
        assert((dir ? apply_rmdir_cmd(&h, c, n, 1, pg) : apply_unlink_cmd(&h, c, n, 1, pg)) == EFS_ERR_UNSUPPORTED);
        c[18 + strlen(nm) + 4] = 1;
        c[18 + strlen(nm) + 3] ^= 1;
        assert((dir ? apply_rmdir_cmd(&h, c, n, 1, pg) : apply_unlink_cmd(&h, c, n, 1, pg)) == EFS_ERR_UNSUPPORTED);
        c[18 + strlen(nm) + 3] ^= 1;
        rc = dir ? apply_rmdir_cmd(&h, c, n, 1, pg) : apply_unlink_cmd(&h, c, n, 1, pg);
        if (!same && stage) {
            assert(rc == EFS_ERR_BUSY);                  /* left the group: no read, no write of the other group's key */
            assert(efs_kv_get(kv, hk, hl, now_v, &nvl) == EFS_OK && nvl == hvl && !memcmp(now_v, hv, hvl));
        } else if (!same) {
            assert(rc == EFS_ERR_BUSY || rc == EFS_OK);  /* SPLITTING: the layout decides; never a crash, checked above */
        } else if (dir && efs_raft_shard_group(efs_kv_inode_shard(ino)) != pg) {
            assert(rc == EFS_ERR_BUSY);                  /* victim is owned by a different group */
        } else {
            assert(rc == EFS_OK);                        /* the entry's own group: applies as before */
        }
        efs_kv_mem_free(kv);
    }
    puts("apply UNLINK/RMDIR: a name that left the entry's group answers BUSY with its dentry untouched PASS");
    return 0;
}
"""

# Decoder slices with controlled storage verdicts.
decoders = '#define HOST_DIR_LEN %s\n' % re.search(r'^#define HOST_DIR_LEN +(\S+)', s, re.M).group(1) + r'''
#include "efs/common.h"
#include "efs/meta_cmd.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdarg.h>
__attribute__((weak)) void efs_telemetry_log(int critical, const char *format, ...) {
    (void)critical; va_list ap; va_start(ap, format); vfprintf(stderr, format, ap); va_end(ap);
}
#include <string.h>
#define APPLY_LOG(...) ((void)0)
struct efs_kv;struct efs_raft_host{struct efs_kv *kv;};
static uint64_t rd64be(const uint8_t *p){uint64_t v=0;for(int i=0;i<8;i++)v=v<<8|p[i];return v;}
static int dir_rc;
static int efs_meta_dir_begin_split(struct efs_kv *k,uint64_t d){(void)k;(void)d;return dir_rc;}
static int efs_meta_dir_migrate_one(struct efs_kv *k,uint64_t d){(void)k;(void)d;return dir_rc;}
static int efs_meta_dir_finish_hashed(struct efs_kv *k,uint64_t d){(void)k;(void)d;return dir_rc;}
''' + 'static int host_dir_migrate_local(struct efs_kv *kv, efs_ino_t dir){return efs_meta_dir_migrate_one(kv,dir);}' + function('static int apply_dir_cmd(') + r'''
int main(void){
    struct efs_raft_host h={0};uint8_t cmd[HOST_DIR_LEN]={EFS_MD_CMD_DIR,EFS_MD_DIR_BEGIN};
    dir_rc=EFS_OK;assert(apply_dir_cmd(&h,cmd,HOST_DIR_LEN,1)==EFS_OK);
    int benign[]={EFS_ERR_NOT_FOUND,EFS_ERR_INVAL,EFS_ERR_BUSY};
    for(unsigned i=0;i<3;i++){dir_rc=benign[i];assert(apply_dir_cmd(&h,cmd,HOST_DIR_LEN,1)==EFS_OK);}
    dir_rc=EFS_ERR_IO;assert(apply_dir_cmd(&h,cmd,HOST_DIR_LEN,1)==EFS_ERR_IO);       /* W130 retry */
    dir_rc=EFS_ERR_NOMEM;assert(apply_dir_cmd(&h,cmd,HOST_DIR_LEN,1)==EFS_ERR_NOMEM);
    dir_rc=EFS_OK;
    assert(apply_dir_cmd(&h,cmd,HOST_DIR_LEN-1,1)==EFS_ERR_UNSUPPORTED);               /* W128 short */
    cmd[1]=99;assert(apply_dir_cmd(&h,cmd,HOST_DIR_LEN,1)==EFS_ERR_UNSUPPORTED);       /* unknown kind */
    puts("apply DIR: storage failures retry, short frame and unknown kind unsupported PASS");
    return 0;
}
'''
with fixture_work(prefix='efs-apply-unsupported-') as d:
    d = Path(d); cc = shlex.split(os.environ.get('CC', 'cc')) + cflags()
    if '-fsanitize=thread' in cc:
        cc.append('-Wno-error=tsan')  # gcc cannot instrument apply_ring.h's fence (as test_apply_ring.py)
    flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-D_GNU_SOURCE', '-I'+str(root/'include'), '-I'+str(root/'src/common')]
    (d/'apply.c').write_text(code)
    (d/'fault.c').write_text('#include "../src/kv/kv_lsm_internal.h"\nvoid fail_batch(struct efs_kv *kv) { ((struct kv_lsm *)kv->ctx)->fail_next_batch=1; }\n')
    subprocess.run(cc+flags+[str(d/'apply.c'), str(d/'fault.c'), libefs(), '-pthread', '-lm', '-ldl', '-o', str(d/'apply')], check=True)
    subprocess.run([str(d/'apply'), str(d/'kv')], check=True, timeout=60)
    (d/'ns.c').write_text(nsprog)
    subprocess.run(cc+flags+[str(d/'ns.c'), libefs(), '-pthread', '-lm', '-ldl', '-o', str(d/'ns')], check=True)
    subprocess.run([str(d/'ns')], check=True, timeout=60)
    (d/'dir.c').write_text(decoders)
    subprocess.run(cc+flags+[str(d/'dir.c'), '-o', str(d/'dir')], check=True)
    subprocess.run([str(d/'dir')], check=True, timeout=30, stderr=subprocess.DEVNULL)
# TXN: short frames and an unknown tag are unsupported (source shape; the
# decoder returns before touching the transaction table).
txn = function('static int apply_txn_cmd(')
assert 'int rc = EFS_ERR_UNSUPPORTED' in txn and txn.count('return EFS_ERR_UNSUPPORTED;') == 1, txn
print('apply decoders: TXN short frames and unknown tags unsupported PASS')
