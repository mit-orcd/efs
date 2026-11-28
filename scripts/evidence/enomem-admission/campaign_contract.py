"""Nonexecuting campaign plan and runtime-receipt contracts.

Constructs argv and validates supplied records only. No launcher, subprocesses,
cgroup writes, signals, mounting or cleanup. Valid data grants no execution authority.
"""
from pathlib import PurePosixPath
import copy, hashlib, json, re
from readiness import LIMITS, check


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

ROLES=('node1','node2','node3','client1','client2')
COMPONENTS=('input','source','build','stores','logs','evidence')


def build_plan(root,ports,tools):
    """Deterministic argv only; no shell, process, file or network operations.

    The complete returned plan is pinned by the grant. Tool identities and ALL
    imported helpers/runtimes belong to the separately frozen input manifest.
    """
    root=PurePosixPath(root)
    check(root.is_absolute() and '..' not in root.parts and len(root.parts)>2,'private root')
    check(type(ports) is list and len(ports)==3 and len(set(ports))==3 and
          all(type(p) is int and 1024<=p<=65535 for p in ports),'three reserved ports')
    check(set(tools)=={'make','cc','python','fusermount','supervisor','systemctl','systemd_run'},'tool inventory')
    for path in tools.values():
        check(type(path) is str and PurePosixPath(path).is_absolute() and '..' not in PurePosixPath(path).parts,'tool path')
    build=root/'build';ep=lambda i:'127.0.0.1:'+str(ports[i-1])
    nodes={}
    for i in range(1,4):
        args=[str(build/'efsd')]
        args += [ep(i)] if i==1 else ['--join',ep(1),'--listen',ep(i)]
        args += [str(root/'stores'/('node'+str(i))),'--quota','2G','--writers','2','--discovery-port','0']
        nodes['node'+str(i)]=args
    mounts=[str(root/'mount1'),str(root/'mount2')]
    clients={'client'+str(i):[str(build/'efs-fuse'),ep(i),mounts[i-1],'-f'] for i in (1,2)}
    return {'schema':1,'root':str(root),'ports':ports.copy(),'limits':dict(LIMITS),
            'components':list(COMPONENTS),'build':[tools['make'],'-C',str(build),'-j2','CC='+tools['cc'],'efsd','efs-fuse','efs-mgmt'],
            'nodes':nodes,'clients':clients,'mounts':mounts,
            'workload':[tools['python'],str(build/'scripts/evidence/enomem-admission/workload.py'),
                        '--owned-campaign',str(build),*mounts,str(root/'evidence/workload')],
            'normal_unmount':[[tools['fusermount'],'-u',m] for m in mounts],
            'tools':dict(tools),'environment':{'EFS_TRANSPORT':'tcp','TMPDIR':str(root)},
            'workload_seconds':240,'mount_start_seconds':30,'shutdown_seconds':45,
            'execution_enabled':False}


def build_peer_plan(root,ports,tools):
    """Fixed two-view diagnostic fixture; never the full qualification plan."""
    plan=build_plan(root,ports,tools)
    plan['qualification_kind']='peer-fixture'
    plan['workload']=[tools['python'],str(PurePosixPath(tools['supervisor']).parent/'qualify_peer_workload.py'),*plan['mounts'],str(PurePosixPath(root)/'evidence/workload')]
    return plan


def build_identity(plan,inputs):
    """Noncircular digest of frozen inputs, command and build environment.
    Generated source and resulting ELF hashes are recorded separately afterward.
    """
    identity={'schema':1,'source_digest':inputs['source_digest'],
              'external_files':inputs['external_files'],'build_argv':plan['build'],
              'environment':plan['environment'],'tools':plan['tools']}
    if 'qualification_trace' in inputs:identity['qualification_trace']=inputs['qualification_trace']
    return digest(identity)


def unit_argv(plan,nonce,manifest_path):
    """Reviewable Linux outer envelope; this function never runs systemd."""
    check(bool(re.fullmatch('[0-9a-f]{32}',nonce)),'unit owner nonce')
    check(PurePosixPath(manifest_path).is_absolute(),'manifest path')
    return [plan['tools']['systemd_run'],'--user','--wait','--pipe','--quiet',
            '--unit=efs-diag-'+nonce+'.service','--setenv=PYTHONDONTWRITEBYTECODE=1','--setenv=PYTHONNOUSERSITE=1','-p','Type=exec','-p','Delegate=yes',
            '-p','MemoryMax=3221225472','-p','MemorySwapMax=0','-p','CPUQuota=200%',
            '-p','RuntimeMaxSec=1200s','-p','TimeoutStopSec=45s','-p','KillMode=control-group',
            '-p','SendSIGKILL=yes','-p','Restart=no',plan['tools']['python'],
            plan['tools']['supervisor'],'--owned-unit',manifest_path]


def validate_runtime(row,nonce,expected=None):
    """Require exact runtime identity/properties, not a truthy receipt flag."""
    check(type(nonce) is str and re.fullmatch('[0-9a-f]{32}',nonce),'runtime nonce')
    required={'nonce','unit','invocation','main_pid','control_group','memory_max',
              'swap_max','cpu_quota_us','runtime_us','kill_mode','restart','delegated'}
    check(type(row) is dict and set(row)==required,'runtime receipt schema')
    check(row['nonce']==nonce and row['unit']=='efs-diag-'+nonce+'.service','runtime owner')
    check(type(row['invocation']) is str and re.fullmatch('[0-9a-f]{32}',row['invocation']),'invocation identity')
    check(type(row['main_pid']) is int and row['main_pid']>0,'supervisor PID')
    p=PurePosixPath(row['control_group'])
    check(p.is_absolute() and '..' not in p.parts and p.name==row['unit'],'control group owner')
    for field,want in [('memory_max',3*1024**3),('swap_max',0),('cpu_quota_us',2000000),('runtime_us',1200000000)]:
        check(type(row[field]) is int and row[field]==want,'runtime limit '+field)
    check(row['kill_mode']=='control-group' and row['restart']=='no' and row['delegated'] is True,'runtime isolation')
    if expected is not None:check(row==expected,'runtime identity or limits replaced')
    return copy.deepcopy(row)

