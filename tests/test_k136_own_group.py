#!/usr/bin/env python3
"""Production lookup/rmdir entry guards with controlled row/receipt collaborators.
No daemon, transport, transaction execution or snapshot qualification is claimed.
--source-root permits retained baseline/mutant source trees outside Git.
"""
from pathlib import Path
import argparse
import contextlib
import hashlib
import json
import os
import shlex
import subprocess
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument('--source-root', type=Path, default=Path(__file__).resolve().parents[1])
parser.add_argument('--case', choices=('lookup', 'rmdir', 'host', 'all'), default='all')
parser.add_argument('--artifacts-dir', type=Path)
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
source = args.source_root

def function(path, signature):
    text = (source / path).read_text()
    start = text.index(signature)
    return text[start:text.index('\n}', start) + 2]

code = r'''
#include "apply_internal.h"
#include "init.h"
#include "efs/session.h"
#include <assert.h>
#include <stdio.h>
static struct efs_meta_row parent_row, victim_row;
static struct efs_meta_dentry current;
static int parent_absent, victim_reads, dent_reads, removes, replay, missing_victim;
static uint8_t group;
int efs_meta_apply_get_inode_tx(struct efs_kv *kv,efs_ino_t ino,
    efs_txn_coord_fn coord,void *ctx,struct efs_meta_row *out) {
    (void)kv;(void)ino;(void)coord;(void)ctx;
    if(parent_absent)return EFS_ERR_NOT_FOUND;
    *out=parent_row;return EFS_OK;
}
int efs_meta_apply_get_inode(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *out) {
    (void)kv;
    assert(efs_raft_shard_group(efs_kv_inode_shard(ino))==group && "foreign victim read");
    if(ino==parent_row.ino) {if(parent_absent)return EFS_ERR_NOT_FOUND;*out=parent_row;}
    else {victim_reads++;if(missing_victim)return EFS_ERR_NOT_FOUND;*out=victim_row;}
    return EFS_OK;
}
int dent_get_tx(struct efs_kv *kv,uint32_t sh,efs_ino_t parent,const char *name,
    efs_txn_coord_fn coord,void *ctx,struct efs_meta_dentry *out) {
    (void)kv;(void)parent;(void)name;(void)coord;(void)ctx;(void)sh;
    dent_reads++;*out=current;return EFS_OK;
}
int opid_hosted(const struct efs_opid *id) {(void)id;return 1;}
int efs_meta_apply_remove_probe(struct efs_kv *kv,efs_ino_t parent,uint32_t dsh,uint32_t admitted,
    const struct efs_opid *id,struct efs_opid_reply *rep) {
    (void)kv;(void)parent;(void)id;
    assert(efs_raft_shard_group(dsh)==group && efs_raft_shard_group(admitted)==group);rep->rc=EFS_OK;return replay;
}
static int rmdir_admitted(struct efs_kv *kv,efs_ino_t parent,const char *name,
    uint64_t now,const struct efs_opid_req *q,uint32_t admitted) {
    (void)kv;(void)parent;(void)name;(void)now;(void)q;(void)admitted;
    assert(efs_raft_shard_group(efs_kv_inode_shard(current.ino))==group && "foreign victim read");
    for(unsigned lane=0;lane<EFS_META_LANES;lane++)
        if(victim_row.layout==EFS_META_LAYOUT_HASHED && (victim_row.used_shards&(1ull<<lane)))
            assert(efs_raft_shard_group(efs_kv_lane_shard(victim_row.ino,lane))==group && "foreign victim lane read");
    removes++;return EFS_OK;
}
'''
code += function('src/meta/meta_apply/lookup.c', 'static int lookup_at(')
code += '\n' + function('src/meta/meta_apply/lookup.c', 'int efs_meta_apply_lookup_row_tx(')
if args.case != 'lookup' and args.case != 'host':
    code += '\n' + function('src/meta/meta_apply/readdir.c', 'int efs_meta_apply_rmdir_group(')
elif args.case == 'host' and 'int efs_meta_apply_rmdir_group(' in (source/'src/meta/meta_apply/readdir.c').read_text():
    code += '\n' + function('src/meta/meta_apply/readdir.c', 'int efs_meta_apply_rmdir_group(')
code += r'''
static void lookup_case(struct efs_kv *kv) {
    struct efs_meta_dentry out;
    parent_absent=1;dent_reads=0;
    assert(lookup_at(kv,1,"stale-child",NULL,NULL,&out)==EFS_ERR_NOT_FOUND && "absent parent is not hashed placement");
    assert(dent_reads==0 && "no guessed dentry reads");
    parent_absent=0;
    parent_row.layout=EFS_META_LAYOUT_HASHED;
    assert(!lookup_at(kv,1,"live",NULL,NULL,&out) && out.ino==current.ino);
    parent_absent=1;
    assert(!efs_meta_apply_lookup_row_tx(kv,&parent_row,"captured",NULL,NULL,&out));
    parent_row.layout=EFS_META_LAYOUT_LOCAL;parent_absent=0;
}
'''
if args.case in ('rmdir','all'):
    code += r'''
static void rmdir_case(struct efs_kv *kv) {
    struct efs_opid_req q={.id={.session_epoch=1,.seq=1}};
    current.ino=2;victim_reads=removes=0;
    assert(efs_meta_apply_rmdir_group(kv,1,"moved",1,NULL,group)==EFS_ERR_BUSY);
    assert(!victim_reads && !removes);
    current.ino=victim_row.ino=3;victim_row.layout=EFS_META_LAYOUT_HASHED;
    unsigned lane;
    for(lane=0;lane<EFS_META_LANES;lane++)
        if(efs_raft_shard_group(efs_kv_lane_shard(3,lane))!=group)break;
    assert(lane<EFS_META_LANES);victim_row.used_shards=1ull<<lane;
    assert(efs_meta_apply_rmdir_group(kv,1,"lanes",1,NULL,group)==EFS_ERR_BUSY);
    assert(!removes);
    victim_row.layout=EFS_META_LAYOUT_SPLITTING;
    assert(efs_meta_apply_rmdir_group(kv,1,"split",1,NULL,group)==EFS_ERR_BUSY);
    victim_row.layout=3;
    assert(efs_meta_apply_rmdir_group(kv,1,"bad-layout",1,NULL,group)==EFS_ERR_PROTO);
    assert(!removes);
    victim_row.layout=EFS_META_LAYOUT_LOCAL;victim_row.used_shards=0;
    assert(!efs_meta_apply_rmdir_group(kv,1,"local",1,NULL,group) && removes==1);
    replay=1;current.ino=2;victim_reads=dent_reads=0;
    assert(!efs_meta_apply_rmdir_group(kv,1,"replay",1,&q,group));
    assert(!victim_reads && !dent_reads && removes==1);
    replay=0;current.ino=3;missing_victim=1;
    assert(efs_meta_apply_rmdir_group(kv,1,"broken",1,NULL,group)==EFS_ERR_IO);
    missing_victim=0;parent_absent=1;dent_reads=0;
    assert(efs_meta_apply_rmdir_group(kv,1,"gone",1,NULL,group)==EFS_ERR_NOT_FOUND && !dent_reads);
}
'''
if args.case in ('host','all'):
    code += r'''
struct efs_raft_host {struct efs_kv *kv;};
static uint64_t rd64be(const uint8_t *p) {return rd64(p);}
static uint32_t rd32be(const uint8_t *p) {return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static const struct efs_opid_req *unlink_cmd_opid(const uint8_t *cmd,
    uint32_t n,uint8_t nl,struct efs_opid_req *q) {
    (void)cmd;(void)n;(void)nl;(void)q;return NULL;
}
#define efs_telemetry_log(...) ((void)0)
#define APPLY_LOG(...) ((void)0)
'''
    code += function('src/meta/meta_apply/namespace.c','int efs_meta_apply_name_in_group(')
    code += function('src/server/raft_host.c','static int remove_admitted(')
    code += function('src/server/raft_host.c','static int apply_rmdir_cmd(')
    code += r'''
static void host_case(struct efs_kv *kv) {
    struct efs_raft_host h={.kv=kv};uint8_t cmd[64]={0};
    cmd[8]=1;cmd[16]=1;cmd[17]=3;memcpy(cmd+18,"mvd",3);
    {uint32_t adm=efs_kv_inode_shard(1);cmd[21]=(uint8_t)(adm>>24);cmd[22]=(uint8_t)(adm>>16);cmd[23]=(uint8_t)(adm>>8);cmd[24]=(uint8_t)adm;cmd[25]=1;}
    parent_absent=0;parent_row.layout=EFS_META_LAYOUT_LOCAL;
    victim_reads=removes=0;current.ino=2;
    assert(apply_rmdir_cmd(&h,cmd,sizeof(cmd),1,group)==EFS_ERR_BUSY);
    assert(!victim_reads && !removes);
}
'''
code += '\nint main(void) { struct efs_kv kv={0}; group=efs_raft_shard_group(1); parent_row.ino=1; current.ino=3;\n'
if args.case in ('lookup','all'):
    code += 'lookup_case(&kv);\n'
if args.case in ('rmdir','all'):
    code += 'rmdir_case(&kv);\n'
if args.case in ('host','all'):
    code += 'host_case(&kv);\n'
code += 'puts("K136 own-group guards PASS");return 0; }\n'
if args.artifacts_dir:
    args.artifacts_dir.mkdir(parents=True, exist_ok=False)
with (contextlib.nullcontext(str(args.artifacts_dir)) if args.artifacts_dir else
      tempfile.TemporaryDirectory(prefix='efs-u2-')) as tmp:
    c = Path(tmp) / 'unit.c'
    binary = Path(tmp) / 'unit'
    c.write_text(code)
    command = shlex.split(os.environ.get('CC', 'cc')) + [
        '-std=c99', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror',
        '-Wno-unused-function', '-Wno-unused-parameter', '-I' + str(root / 'include'),
        '-I' + str(root / 'src/meta/meta_apply'), str(c),
        str(root / 'src/kv/kv_key.c'), '-o', str(binary)]
    def run(cmd, label):
        result = subprocess.run(cmd, capture_output=True, text=True)
        print(result.stdout, end='')
        print(result.stderr, end='', file=__import__('sys').stderr)
        if args.artifacts_dir:
            (Path(tmp) / (label + '.json')).write_text(json.dumps({
                'command': cmd, 'exit': result.returncode,
                'stdout': result.stdout, 'stderr': result.stderr}, indent=2))
        return result.returncode
    rc = run(command, 'compile')
    if args.artifacts_dir:
        (Path(tmp) / 'SHA256SUMS').write_text(''.join(
            hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.name + '\n'
            for p in (c, binary) if p.exists()))
    if rc:
        raise SystemExit(2)  # setup failure is never a mutant kill
    rc = run([str(binary)], 'run')
    raise SystemExit(1 if rc else 0)
