#!/usr/bin/env python3
"""Reproduce U4 local controls; no live/product qualification is inferred.

Usage: python3 scripts/evidence/u4/local_receipts.py OUTSIDE_GIT_NEW_DIRECTORY
Every baseline/mutant must compile and fail a runtime assertion. Timeouts and
compile errors remain failures, never kills. Source snapshots/logs stay outside
Git. No source tree mutation, cleanup, timeout changes or repeat-until-green.
"""
from pathlib import Path
import hashlib,json,os,subprocess,sys
ROOT=Path(__file__).resolve().parents[3]
BASE='00d306feaf35400913ce9c24749470b11b858164'
if len(sys.argv)!=2:raise SystemExit(__doc__)
out=Path(sys.argv[1]).resolve()
if out.exists():raise SystemExit('Output must be a new directory')
if out==ROOT or ROOT in out.parents:raise SystemExit('Raw output must be outside the source repository')
out.mkdir(parents=True)
def git(*args):return subprocess.check_output(['git','-C',str(ROOT),*args])
def digest(data):return hashlib.sha256(data).hexdigest()
files=git('ls-files').decode().splitlines()
def manifest():return {p:digest((ROOT/p).read_bytes()) for p in files if (ROOT/p).is_file() and not p.startswith('graphify-out/')}
initial=manifest();(out/'source-manifest.json').write_text(json.dumps({'head':git('rev-parse','HEAD').decode().strip(),'base':BASE,'files':initial},indent=2)+'\n')
snap=out/'sources';snap.mkdir()
paths=['src/client/inode_rpc.c','src/meta/meta_apply/namespace.c','src/meta/meta_apply/xattr.c','src/meta/session.c','src/meta/lock.c','src/server/raft_host.c','src/server/handler.c','src/meta/append_plan.c','src/meta/meta_apply/mtime.c','src/meta/meta_apply/init.c','src/meta/meta_apply/attr.c','src/client/efs_fuse/open.c','src/client/efs_fuse/release.c']
current={p:(ROOT/p).read_text() for p in paths}
def save(name,text):
 p=snap/name;p.write_text(text);return str(p)
cp={p:save(p.replace('/','_'),text) for p,text in current.items()}
bp={p:save('baseline_'+p.replace('/','_'),git('show',BASE+':'+p).decode()) for p in paths}
def mutate(label,path,old,new,scope=None):
 s=current[path]
 if scope:
  a=s.index(scope);b=s.index('\n}',a)+2;t=s[a:b];assert old in t,(label,old);s=s[:a]+t.replace(old,new,1)+s[b:]
 else:
  assert old in s,(label,old);s=s.replace(old,new,1)
 assert s!=current[path];return save(label+'.c',s)
PREWAIT='5d392d9d7b7b895f830372557dc0ca19f77f1a3b'
pw={p:save('prewait_'+p.replace('/','_'),git('show',PREWAIT+':'+p).decode()) for p in ['src/server/handler.c','src/client/efs_fuse/open.c','src/client/efs_fuse/release.c']}
configs={
 'waitwire':('tests/test_u4_wait_wire.py',{'EFS_U4_WAIT_CLIENT_SOURCE':cp['src/client/inode_rpc.c'],'EFS_U4_FLOCK_SOURCE':cp['src/meta/lock.c'],'EFS_U4_FLOCK_HOST_SOURCE':cp['src/server/raft_host.c'],'EFS_U4_FLOCK_HANDLER_SOURCE':cp['src/server/handler.c']},{'EFS_U4_FLOCK_HANDLER_SOURCE':pw['src/server/handler.c']}),
 'waitclose':('tests/test_u4_wait_close.py',{'EFS_U4_WAIT_CLIENT_SOURCE':cp['src/client/inode_rpc.c'],'EFS_U4_WAIT_OPEN_SOURCE':cp['src/client/efs_fuse/open.c'],'EFS_U4_WAIT_CLOSE_SOURCE':cp['src/client/efs_fuse/open.c']},{'EFS_U4_WAIT_CLOSE_SOURCE':pw['src/client/efs_fuse/open.c']}),
 'waitrelease':('tests/test_flock_description_release.py',{'EFS_U4_RELEASE_SOURCE':cp['src/client/efs_fuse/release.c']},{'EFS_U4_RELEASE_SOURCE':pw['src/client/efs_fuse/release.c']}),
 'readdir':('tests/test_u4_readdir_retry.py',{'EFS_U4_SOURCE':cp['src/client/inode_rpc.c']},{'EFS_U4_SOURCE':bp['src/client/inode_rpc.c']}),
 'setattr':('tests/test_u4_setattr_receipt.py',{'EFS_U4_SETATTR_SOURCE':cp['src/meta/meta_apply/namespace.c'],'EFS_U4_SETATTR_HOST_SOURCE':cp['src/server/raft_host.c']},{'EFS_U4_SETATTR_SOURCE':bp['src/meta/meta_apply/namespace.c']}),
 'xattr':('tests/test_u4_xattr_receipt.py',{'EFS_U4_XATTR_SOURCE':cp['src/meta/meta_apply/xattr.c'],'EFS_U4_XATTR_HOST_SOURCE':cp['src/server/raft_host.c'],'EFS_U4_XATTR_HANDLER_SOURCE':cp['src/server/handler.c'],'EFS_U4_XATTR_CLIENT_SOURCE':cp['src/client/inode_rpc.c']},{'EFS_U4_XATTR_SOURCE':bp['src/meta/meta_apply/xattr.c']}),
 'hold':('tests/test_u4_hold_receipt.py',{'EFS_U4_HOLD_SOURCE':cp['src/meta/session.c'],'EFS_U4_HOLD_HOST_SOURCE':cp['src/server/raft_host.c']},{'EFS_U4_HOLD_SOURCE':bp['src/meta/session.c']}),
 'flock':('tests/test_u4_flock_receipt.py',{'EFS_U4_FLOCK_SOURCE':cp['src/meta/lock.c'],'EFS_U4_FLOCK_HOST_SOURCE':cp['src/server/raft_host.c'],'EFS_U4_FLOCK_HANDLER_SOURCE':cp['src/server/handler.c']},{'EFS_U4_FLOCK_SOURCE':bp['src/meta/lock.c']}),
 'waitqueue':('tests/test_u4_wait_queue.py',{'EFS_U4_WAIT_HOST_SOURCE':cp['src/server/raft_host.c']},{'EFS_U4_WAIT_HOST_SOURCE':bp['src/server/raft_host.c']}),
 'wait':('tests/test_u4_wait_terminal.py',{'EFS_U4_FLOCK_SOURCE':cp['src/meta/lock.c'],'EFS_U4_CLIENT_SOURCE':cp['src/client/inode_rpc.c'],'EFS_U4_FLOCK_HOST_SOURCE':cp['src/server/raft_host.c']},{'EFS_U4_FLOCK_SOURCE':bp['src/meta/lock.c']}),
 'utimens':('tests/test_u4_utimens_receipt.py',{'EFS_U4_MTIME_OWNED_SOURCE':cp['src/meta/append_plan.c'],'EFS_U4_MTIME_SOURCE':cp['src/meta/meta_apply/mtime.c'],'EFS_U4_MTIME_INIT_SOURCE':cp['src/meta/meta_apply/init.c'],'EFS_U4_MTIME_ATTR_SOURCE':cp['src/meta/meta_apply/attr.c'],'EFS_U4_MTIME_HOST_SOURCE':cp['src/server/raft_host.c']},{'EFS_U4_MTIME_OWNED_SOURCE':bp['src/meta/append_plan.c']})}
mutants=[
 ('waitwire','fence_hides_receipt','EFS_U4_FLOCK_HOST_SOURCE',mutate('wire_fence_hides_receipt','src/server/raft_host.c','    if(rc==EFS_OK) {\n        known=host_lock_receipt_proof','    if(rc==EFS_OK && host_sess_gate(h,ino,q->id.client_uuid,q->id.session_epoch)==EFS_OK) {\n        known=host_lock_receipt_proof','void server_raft_host_wait(')),
 ('waitwire','ignore_generation','EFS_U4_WAIT_CLIENT_SOURCE',mutate('wire_ignore_generation','src/client/inode_rpc.c',' || reply.inode.generation!=r->generation','','int efs_client_wait_submit_rpc(')),
 ('waitwire','ignore_marker','EFS_U4_WAIT_CLIENT_SOURCE',mutate('wire_ignore_marker','src/client/inode_rpc.c','if(reply.inode.nlink==EFS_FLOCK_WAIT_KNOWN)','if(reply.inode.nlink<=EFS_FLOCK_WAIT_KNOWN)','int efs_client_wait_submit_rpc(')),
 ('waitwire','omit_receipt_generation','EFS_U4_FLOCK_SOURCE',mutate('wire_omit_generation','src/meta/lock.c','.extra=r->generation','.extra=0')),
 ('waitclose','no_close_barrier','EFS_U4_WAIT_CLOSE_SOURCE',mutate('close_no_barrier','src/client/efs_fuse/open.c','int wait_rc=open_wait_barrier(owner,0,0,0,0,1);','int wait_rc=EFS_OK;','static int efs_open_release_pending_run(')),
 ('waitclose','lose_description_release','EFS_U4_WAIT_OPEN_SOURCE',mutate('close_lose_release','src/client/efs_fuse/open.c','open_release_owed(r,w);open_wait_schedule(r,w,1);','open_wait_schedule(r,w,1);','int efs_open_flock_release_locked(')),
 ('waitclose','no_pending_cap','EFS_U4_WAIT_OPEN_SOURCE',mutate('close_no_pending_cap','src/client/efs_fuse/open.c','if(g_open_wait_nodes>=EFS_OPID_REPLY_CACHE)','if(0)')),
 ('waitclose','no_owned_cap','EFS_U4_WAIT_OPEN_SOURCE',mutate('close_no_owned_cap','src/client/efs_fuse/open.c','if(count>=EFS_LOCK_CAP)','if(count==UINT_MAX)')),
 ('waitrelease','forget_recorded_owner','EFS_U4_RELEASE_SOURCE',mutate('release_forget_owner','src/client/efs_fuse/release.c','fi->flock_release || (description && description->flock_owner_known)','fi->flock_release')),

 ('waitqueue','recheck_proved_result','EFS_U4_WAIT_HOST_SOURCE',mutate('waitqueue_recheck_proved_result','src/server/raft_host.c','                if(req->request.id.seq) {','                if(0 && req->request.id.seq) {','static int host_lock_wait(')),
 ('waitqueue','fence_overrides_terminal','EFS_U4_WAIT_HOST_SOURCE',mutate('waitqueue_fence_overrides_terminal','src/server/raft_host.c','if(w->fenced && !terminal)','if(w->fenced && terminal>=0)','static int lock_wait_finish(')),
 ('wait','log_conflict_terminal','EFS_U4_FLOCK_HOST_SOURCE',mutate('wait_log_conflict_terminal','src/server/raft_host.c','rc=efs_lock_wait_grant(h->kv,&r);','rc=efs_lock_grant(h->kv,&r);','static int apply_lock_cmd(')),
 ('wait','cancel_dispatch_grants','EFS_U4_FLOCK_HOST_SOURCE',mutate('wait_cancel_dispatch_grants','src/server/raft_host.c','rc=efs_lock_wait_cancel(h->kv,&r);','rc=efs_lock_wait_grant(h->kv,&r);','static int apply_lock_cmd(')),
 ('wait','cancel_wrong_group','EFS_U4_FLOCK_HOST_SOURCE',mutate('wait_cancel_wrong_group','src/server/raft_host.c','cmd[1]==EFS_MD_LOCK_WAIT_GRANT || cmd[1]==EFS_MD_LOCK_WAIT_CANCEL)) {','cmd[1]==EFS_MD_LOCK_WAIT_GRANT)) {')),
 ('waitqueue','no_join','EFS_U4_WAIT_HOST_SOURCE',mutate('waitqueue_no_join','src/server/raft_host.c','if (req->request.id.seq) {','if (0 && req->request.id.seq) {','static int host_lock_wait(')),
 ('wait','complete_conflict','EFS_U4_FLOCK_SOURCE',mutate('wait_complete_conflict','src/meta/lock.c','return waiting ? EFS_ERR_AGAIN : lock_complete(kv,req,EFS_ERR_AGAIN,NULL,0);','return (void)waiting,lock_complete(kv,req,EFS_ERR_AGAIN,NULL,0);','static int lock_grant(')),
 ('wait','cancel_without_receipt','EFS_U4_FLOCK_SOURCE',mutate('wait_cancel_without_receipt','src/meta/lock.c','return efs_lock_refuse(kv, req);','return (void)kv,(void)req,EFS_ERR_AGAIN;','int efs_lock_wait_cancel(')),
 ('wait','no_probe','EFS_U4_FLOCK_SOURCE',mutate('wait_no_probe','src/meta/lock.c','    if(rc)return receipt.rc;','    /* ignore receipt */','static int lock_grant(')),
 ('wait','unbounded_issuance','EFS_U4_CLIENT_SOURCE',mutate('wait_unbounded_issuance','src/client/inode_rpc.c','if(slot<0 || (low && g_client.opid_next-low>=EFS_OPID_REPLY_CACHE))','if(slot<0)','static int opid_take_locked(')),
 ('readdir','no_hook','EFS_U4_SOURCE',mutate('readdir_no_hook','src/client/inode_rpc.c','    efs_client_conn_await_reply(nid, conn);\n','', 'int efs_client_rpc_readdir_cur(')),
 ('setattr','no_probe','EFS_U4_SETATTR_SOURCE',mutate('setattr_no_probe','src/meta/meta_apply/namespace.c','        if (rc) return reply.rc;','        /* ignore receipt */','int efs_meta_apply_setattr(')),
 ('setattr','no_host_identity','EFS_U4_SETATTR_HOST_SOURCE',mutate('setattr_no_host_identity','src/server/raft_host.c','    sa.request = *q;\n','','void server_raft_host_setattr(')),
 ('xattr','no_probe','EFS_U4_XATTR_SOURCE',mutate('xattr_no_probe','src/meta/meta_apply/xattr.c','        if (rc) return reply.rc;','        /* ignore receipt */','int efs_meta_apply_xattr_op(')),
 ('xattr','no_error_receipts','EFS_U4_XATTR_SOURCE',mutate('xattr_no_error_receipts','src/meta/meta_apply/xattr.c','    reply.rc = rc;','    if(rc!=EFS_OK)return rc;\n    reply.rc = rc;','int efs_meta_apply_xattr_op(')),
 ('hold','no_probe','EFS_U4_HOLD_SOURCE',mutate('hold_no_probe','src/meta/session.c','    if(rc)return result.rc;','    /* ignore receipt */','int efs_lease_hold_apply(')),
 ('hold','no_close_obligation','EFS_U4_HOLD_SOURCE',mutate('hold_no_close_obligation','src/meta/session.c','    if(!open && gen && result.rc==EFS_OK) {','    if(0 && !open && gen && result.rc==EFS_OK) {','int efs_lease_hold_apply(')),
 ('flock','no_probe','EFS_U4_FLOCK_SOURCE',mutate('flock_no_probe','src/meta/lock.c','    if(rc)return receipt.rc;','    /* ignore receipt */','static int lock_grant(')),
 ('flock','recheck_result','EFS_U4_FLOCK_HOST_SOURCE',mutate('flock_recheck_result','src/server/raft_host.c','if (rc == EFS_OK && kind == EFS_MD_LOCK_GRANT && !q)','if (rc == EFS_OK && kind == EFS_MD_LOCK_GRANT)','void server_raft_host_flock(')),
 ('utimens','no_receipt_image','EFS_U4_MTIME_OWNED_SOURCE',mutate('utimens_no_receipt_image','src/meta/append_plan.c','if(rc==EFS_OK && c->record)rc=c->ops->prepare(c->ctx,tx,parts,&c->receipt);','/* ignore receipt image */','static int mtime_owner_prepare(')),
 ('utimens','no_window_intent','EFS_U4_MTIME_INIT_SOURCE',mutate('utimens_no_window_intent','src/meta/meta_apply/init.c','    if(rc==EFS_OK)rc=efs_txn_key_exclusive(kv,key,klen);\n','','int opid_item(')),
 ('utimens','raw_replay_read','EFS_U4_MTIME_HOST_SOURCE',mutate('utimens_raw_replay_read','src/server/raft_host.c','efs_txn_read(h->kv,key,kn,host_txn_read_coord,&txn,value,&vn)','efs_kv_get(h->kv,key,kn,value,&vn)','static void host_utimens(')),
 ('utimens','atime_no_probe','EFS_U4_MTIME_ATTR_SOURCE',mutate('utimens_atime_no_probe','src/meta/meta_apply/attr.c','        if(rc)return receipt.rc;','        /* ignore receipt */','int efs_meta_apply_utimens('))]
records=[]
def run(family,name,extra,expected):
 script,base,_=configs[family];env={**base,**extra,'EFS_U4_RAW_DIR':str(out/(family+'-'+name))};cmd=[sys.executable,script]
 entry={'family':family,'name':name,'command':cmd,'env':env,'expected':expected}
 try:
  result=subprocess.run(cmd,cwd=ROOT,env={**os.environ,**env},capture_output=True,text=True,timeout=5)
  (out/(family+'-'+name+'-driver.log')).write_text(result.stdout+result.stderr);entry['exit']=result.returncode
  p=Path(env['EFS_U4_RAW_DIR'])/'record.json';detail=json.loads(p.read_text()) if p.exists() else {}
  entry['build_exit']=detail.get('build_exit');entry['run_exit']=detail.get('run_exit')
  assertion=p.exists() and 'Assertion' in (p.parent/'run.log').read_text() if (p.parent/'run.log').exists() else False
  entry['pass']=result.returncode==0 if expected=='pass' else result.returncode!=0 and detail.get('build_exit')==0 and detail.get('run_exit')==-6 and assertion
 except subprocess.TimeoutExpired as error:
  entry.update(timeout=True,pass_=False);entry['pass']=False
  (out/(family+'-'+name+'-timeout.log')).write_bytes((error.stdout or b'')+(error.stderr or b''))
 records.append(entry);(out/'runs.json').write_text(json.dumps(records,indent=2)+'\n');print(f"{family} {name}: {'PASS' if entry['pass'] else 'FAIL'}",flush=True)
for family,(_,_,baseline) in configs.items():
 run(family,'candidate',{},'pass');run(family,'baseline',baseline,'assertion')
 for sanitizer,flag in [('asan','EFS_TEST_SANITIZE'),('tsan','EFS_TEST_TSAN')]:run(family,sanitizer,{flag:'1'},'pass')
for family,name,key,value in mutants:run(family,'mutant-'+name,{key:value},'assertion')
unchanged=initial==manifest();(out/'source-unchanged.json').write_text(json.dumps({'unchanged':unchanged},indent=2)+'\n')
lines=[digest(p.read_bytes())+'  '+str(p.relative_to(out)) for p in sorted(out.rglob('*')) if p.is_file() and p.name!='SHA256SUMS'];(out/'SHA256SUMS').write_text('\n'.join(lines)+'\n')
raise SystemExit(0 if unchanged and all(r['pass'] for r in records) else 1)
