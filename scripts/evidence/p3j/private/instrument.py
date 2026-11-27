#!/usr/bin/env python3
"""Materialize instrumentation in a NEW private clone; never patches normal source in place."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[4]

def instrument(source):
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError('source boundary changed: ' + old[:80])
        source = source.replace(old, new)
    replace('static int host_apply(void *app,', '#include "p3j_private/host_adapter.h"\n\nstatic int host_apply(void *app,')
    replace('    clen = plen - 1;\n    if(efs_md_cmd_retired', '    clen = plen - 1;\n    __attribute__((cleanup(pj_scope_end))) struct pj_scope pj_request = pj_scope_start(h,group,cmd,clen,out);\n    if(efs_md_cmd_retired')
    replace('    propose_q_add();', '    if(clen && (cmd[0]==EFS_MD_CMD_PUT_TICKET_ADMIT || cmd[0]==EFS_MD_CMD_PUT_TICKET_ADMIT_BATCH))pj_ready(pj_current);\n    propose_q_add();')
    for call in ('efs_raft_propose_local', 'efs_raft_propose'):
        old = f'            rc = {call}(r, cmd, clen, idx);'
        replace(old, '            uint64_t pj_proposal=pj_boundary(pj_current,group,h->raft_id,efs_raft_term(r),clen?cmd[0]:0);\n' + old + '\n            pj_proposed(pj_proposal,rc,rc==EFS_OK && idx?*idx:0);')
    replace('                             : (uint64_t)HOST_READ_TRIES * HOST_TICK_US);', '                             : (uint64_t)HOST_READ_TRIES * HOST_TICK_US);\n    pj_wait_note("start",group,idx,&w);')
    replace('            if (efs_apply_wait_expired(&w, now_us_(), progress)) {', '            if (efs_apply_wait_expired(&w, now_us_(), progress)) {\n                pj_wait_note("timeout",group,idx,&w);')
    replace('            if (w.extensions != before)\n', '            if (w.extensions != before)pj_wait_note("extend",group,idx,&w);\n            if (w.extensions != before)\n')
    return '#ifndef EFS_PRIVATE_P3J_OUTPUT\n#error "private build requires compile-time capture path"\n#endif\n' + source

def instrument_core(source):
    edits = [
        ('        if (is_cfg_cmd(cmd, clen)) {',
         '        pj_core_commit(r->id,r->boot_id,r->group,idx,term,cmd,clen);\n        if (is_cfg_cmd(cmd, clen)) {'),
        ('    return r;\n}\n\nvoid efs_raft_free',
         '    pj_core_lifecycle("core_open",r->id,r->boot_id,r->group,r->commit_index,r->last_applied,r->snap_idx);\n    return r;\n}\n\nvoid efs_raft_free'),
        ('    if (r->snap_handle && r->snap_close)\n        r->snap_close(r->snap_handle);\n    free(r);',
         '    pj_core_lifecycle("core_close",r->id,r->boot_id,r->group,r->commit_index,r->last_applied,r->snap_idx);\n    if (r->snap_handle && r->snap_close)\n        r->snap_close(r->snap_handle);\n    free(r);')]
    for old,new in edits:
        if source.count(old)!=1:raise ValueError('core boundary changed: '+old[:60])
        source=source.replace(old,new)
    return ('#include <stdint.h>\nextern void pj_core_commit(int, uint64_t, int, uint64_t, uint64_t, const uint8_t *, uint32_t);\n'
            'extern void pj_core_lifecycle(const char *,int,uint64_t,int,uint64_t,uint64_t,uint64_t);\n' + source)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--dest',type=Path,required=True); args=ap.parse_args()
    if args.dest.exists(): raise ValueError('destination must be new')
    subprocess.run(['git','clone','--no-hardlinks',str(ROOT),str(args.dest)],check=True)
    src=ROOT/'src/server/raft_host.c'; target=args.dest/'src/server/raft_host.c'
    target.write_text(instrument(src.read_text()))
    core=ROOT/'src/raft/raft.c'
    (args.dest/'src/raft/raft.c').write_text(instrument_core(core.read_text()))
    dest=args.dest/'src/server/p3j_private'; dest.mkdir()
    for name in ('recorder.h','host_adapter.h'): shutil.copyfile(Path(__file__).with_name(name),dest/name)
    names=subprocess.check_output(['git','ls-files','-z','src','include','deps','Makefile'],cwd=args.dest).decode().split('\0')
    build_sources={name:hashlib.sha256((args.dest/name).read_bytes()).hexdigest() for name in names if name and (args.dest/name).is_file()}
    build_sources.update({str(p.relative_to(args.dest)):hashlib.sha256(p.read_bytes()).hexdigest() for p in dest.iterdir()})
    token=hashlib.sha256(json.dumps(build_sources,sort_keys=True).encode()).hexdigest()
    target.write_text('#define P3J_SOURCE_TOKEN "'+token+'"\n'+target.read_text())
    manifest={'source_token':token,'build_sources_before_token':build_sources,'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
              'source_dirty':bool(subprocess.check_output(['git','status','--porcelain'],cwd=ROOT)),
              'files':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [src,core,*Path(__file__).parent.glob('*') ] if p.is_file()},
              'instrumented_host_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),
              'instrumented_core_sha256':hashlib.sha256((args.dest/'src/raft/raft.c').read_bytes()).hexdigest(),
              'performance_comparable':False,'linux_live':'NOTRUN'}
    (args.dest/'p3j-source.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(args.dest)
if __name__=='__main__':main()
