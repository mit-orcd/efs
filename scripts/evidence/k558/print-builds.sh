# diagnostic build of head (never committed): which step of the slow stat() waits
R=$HOME/orcd/scratch/efs/25ecba6e2925-k558gate; S=/data1/03/k558g-25ecba6e2925
export EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
run() { # dir run-name
  cd $R/$1; export TMPDIR=$S/$2 EFS_STORE_ROOT=$S/$2; mkdir -p $TMPDIR
  s=$(date -u +%T)
  K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/test_k106_halt_fsync_live.py > $TMPDIR/out.log 2>&1
  echo "$2 rc=$? utc=$s..$(date -u +%T) $(grep -o '^K106 stat.*' $TMPDIR/out.log)"
}
for r in 9 10; do
  if [ $r = 9 ]; then run head head-k106-r9; run base base-k106-r9; else run base base-k106-r10; run head head-k106-r10; fi
done
for B in new old; do
C=0f4bacd310fa; [ $B = old ] && C=fc76d414e1eb
mkdir $R/$B && git -C $HOME/orcd/scratch/efs/efs-src.git archive $C | tar -x -C $R/$B || exit 1
cd $R/$B; B=$B python3 - <<'PY' || exit 1
import os
def swap(p,a,b):
    t=open(p).read(); assert t.count(a)==1,(p,a,t.count(a)); open(p,'w').write(t.replace(a,b))
p='src/client/inode_rpc.c'
if os.environ['B']=='new':
    swap(p,"        rc = efs_client_delegation_view(ino, gen, id, v);\n    efs_client_rpc_set_deadline_ms(previous);",
     '        rc = efs_client_delegation_view(ino, gen, id, v),\n        fprintf(stderr, "k558-retry ino=%llu attempt=%u rc=%d t=%llu end=%llu\\n", (unsigned long long)ino, attempt, rc, (unsigned long long)efs_wait_now_ms(), (unsigned long long)end);\n    efs_client_rpc_set_deadline_ms(previous);')
swap(p,"    int rc = delegation_query(efs_kv_inode_shard(ino), EFS_MD_REQ_DELEGATION, ino, gen, id, &r, NULL);\n",
 '    uint64_t k0 = efs_wait_now_ms();\n    int rc = delegation_query(efs_kv_inode_shard(ino), EFS_MD_REQ_DELEGATION, ino, gen, id, &r, NULL);\n    if (efs_wait_now_ms() - k0 > 500)\n        fprintf(stderr, "k558-view ino=%llu rc=%d ms=%llu\\n", (unsigned long long)ino, rc, (unsigned long long)(efs_wait_now_ms() - k0));\n')
for p,v in (('src/client/efs_fuse/getattr.c','getattr'),('src/client/efs_fuse/lookup.c','lookup')):
    t=open(p).read()
    h='#define K558T(what, call) ({ uint64_t k0 = efs_wait_now_ms(); __typeof__(call) k = (call); if (efs_wait_now_ms() - k0 > 500) fprintf(stderr, "k558-step %s %s ms=%llu rc=%d\\n", "'+v+'", what, (unsigned long long)(efs_wait_now_ms() - k0), (int)k); k; })\n'
    i=t.rindex('#include'); i=t.index('\n',i)+1; t=t[:i]+h+t[i:]
    for call in ('efs_metadata_begin(&barrier, &identified, 1)','efs_client_rpc_getattr(g_client.export_id, ino, &raw)','efs_client_rpc_getattr(g_client.export_id, ino, &row)','efs_client_rpc_lookup_parent(g_client.export_id, parent, name, row, &directory)','efs_metadata_end(&barrier)'):
        t=t.replace('= '+call,'= K558T("%s", %s)'%(call.split('(')[0],call)).replace('? '+call,'? K558T("%s", %s)'%(call.split('(')[0],call))
    open(p,'w').write(t)
    print(p,t.count('K558T("'))
# handler-level time too: a stat that waits outside the named steps shows as handler only
p='src/client/efs_fuse/ll_run.c'
for call,fmt,arg in (('rc = efs_fuse_lookup_at(parent, name, &e);','lookup name=%s','name'),('rc = efs_fuse_getattr_ino(ino, &st, fi);','getattr ino=%llu','(unsigned long long)ino')):
    swap(p,call,'{ uint64_t k0 = efs_wait_now_ms(); '+call+' if (efs_wait_now_ms() - k0 > 500) fprintf(stderr, "k558-handler '+fmt+' ms=%llu rc=%d\\n", '+arg+', (unsigned long long)(efs_wait_now_ms() - k0), rc); }')
PY
nice make -j16 all tests/faults/efsd tests/faults/fullwait-client > build.log 2>&1 || { echo build failed $B; grep error: build.log | head; exit 1; }
done
for r in 1 2 3 4; do
  [ $((r % 2)) = 1 ] && arms="new old" || arms="old new"
  for a in $arms; do
    cd $R/$a; export TMPDIR=$S/$a-r$r EFS_STORE_ROOT=$S/$a-r$r; mkdir -p $TMPDIR
    s=$(date -u +%T)
    K106_KEEP=1 K106_META=1 K106_QUOTA=16G timeout 600 python3 tests/test_k106_halt_fsync_live.py > $TMPDIR/out.log 2>&1
    echo "r$r $a rc=$? utc=$s..$(date -u +%T) $(grep -o '^K106 stat.*' $TMPDIR/out.log)"
    python3 - $(sed -n 's/.*, work //p' $TMPDIR/out.log | tail -1) <<'PY'
import json,sys
ops=[json.loads(l) for l in open(sys.argv[1]+'/ops.jsonl')]
st=max((o for o in ops if o[1]=='stat'),key=lambda o:o[3])
print('  slowest stat thread=%d start=%.3f dur=%s errno=%d'%(st[0],st[2],st[3],st[4]))
for o in ops:
    if o[1] in ('rename','mkdir','unlink','rmdir') and o[3]>1 and o[2]<st[2]+st[3] and o[2]+o[3]>st[2]:
        print('  overlaps %s thread=%d start=%+.3f dur=%s'%(o[1],o[0],o[2]-st[2],o[3]))
PY
    grep "k558-\|node-waiter-cut\|slow-ok" $TMPDIR/efs-k106-*/c/mnt.log | cut -c1-200 | head -30
  done
done
echo ALLDONE
