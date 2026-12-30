import re,subprocess,sys
d=sys.argv[1]
page=open('docs/status/2026-12/byhand-cells-104-20261230.md').read()
cmd={int(m[1]):m[2] for m in re.finditer(r'^\| (\d+) \|[^\n]*?\| `([^`]+)`',page,re.M)}
cmd[35]='python3 scripts/evidence/k664/dirty_group_cell.py'
def row(n,ib):
    c=cmd[n].replace('<IB address>',ib)
    if 'EFS_TRANSPORT=rdma' in c and 'EFS_RDMA_DEV' not in c: c='EFS_RDMA_DEV=mlx5_2 '+c
    return f'r{n:02d}|{c}'
ev='python3 scripts/evidence/'
A=[row(n,'-') for n in (1,3,*range(5,13),33,34,35)]
A+=['k522|python3 tests/test_k522_rewind_mounted.py',
    f'k589-fsync|{ev}k589/stop_fsync_cell.py',f'k589-ns-mkdir|{ev}k589/stop_ns_cell.py mkdir',
    f'k589-ns-rename|{ev}k589/stop_ns_cell.py rename',f'k589-cut|{ev}k589/stop_cut_cell.py',
    f'k590|{ev}k589/resend_unhosted_cell.py','k614-term|python3 tests/test_k614_second_signal.py TERM',
    'k614-hup|python3 tests/test_k614_second_signal.py HUP',f'k626|{ev}k626/open_unlink.py']
ib='172.16.223.59'
C=[row(n,ib) for n in (13,14,15,16,17,18,31,46,47,57,58,60,61)]
C+=['r63|C3_KEEP=$R/c3logs '+cmd[63],
    'r62|cd $R/tree62 && python3 scripts/evidence/k583/hop_counters.py head && make -j16 efsd efs-mgmt efs-fuse tests/faults/efsd && python3 scripts/evidence/k583/hop_cell.py $R/w62']
open(d+'/A.list','w').write('\n'.join(A)+'\n'); open(d+'/C.list','w').write('\n'.join(C)+'\n')
