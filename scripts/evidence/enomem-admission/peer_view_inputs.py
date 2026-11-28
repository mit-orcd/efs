"""Generated-file dependencies across two source-bound private EFS views.

EFS lookup.c exports the authoritative ino with FUSE generation 1. Allocation
in meta_apply/init.c refuses every inode with durable transaction history, so
numbers are not reused within a fresh export. Generation 1 is NOT FileID's
metadata generation. The export salt, private nodes/stores and producer lineage
must be proved before this correspondence is usable.
"""
import re
from readiness import check
from campaign_contract import digest

CONTRACT={'src/client/efs_fuse/lookup.c': 'b82fae886cd9b0e3cb10968b5b1a10ba2b6b6bd7d282986db3917e835f8eeb6d', 'src/client/efs_fuse/ll_run.c': '026a7cace8a89979d8cd4447048070820935efb01cc2bb14025af6fbc50404cd', 'src/client/efs_fuse/namespace.c': '42de5f4d8d25f4e121286f2c05039622de81d87b1bc66df974b564f8fcc51b2a', 'src/meta/meta_apply/init.c': 'b43c0b51cb589cd3273d8b7d0596f2376f4ca4ab09f1d37ee5a7e1f6ebd0da68'}


def validate(proof,events,owners,mount_namespace):
    check(proof['source_contract']==CONTRACT,'unreviewed EFS object-identity source contract')
    plan=proof['plan'];inputs=proof['inputs'];nonce=proof['nonce'];cluster=proof['cluster'];views=proof['views']
    check(cluster['nonce']==nonce and cluster['build_digest']==inputs['build_digest'] and cluster['source_digest']==inputs['source_digest'],'cluster build/source/nonce')
    check(len(cluster['nodes'])==3 and len(views)==2,'private topology denominator')
    pids=set();instances=set();salts=set()
    def producer(row,role):
        check(row['nonce']==nonce and row['build_digest']==inputs['build_digest'] and row['source_digest']==inputs['source_digest'],'peer producer build/source/nonce')
        check(re.fullmatch('[0-9a-f]{64}',row['process_start_digest']) and re.fullmatch('[0-9a-f]{32}',row['producer_instance']),'producer identity')
        pid=row['pid'];check(pid not in pids and row['producer_instance'] not in instances,'reused producer identity');pids.add(pid);instances.add(row['producer_instance'])
        check(owners.get(pid)==proof['owner_anchor'],'producer outside owner lineage')
        argv=plan['nodes'][role] if role.startswith('node') else plan['clients'][role]
        observation=proof['producer_observations'][role]
        check(observation['process']['pid']==pid and digest(observation['process'])==row['process_start_digest'],'producer start identity mismatch')
        check(observation['cgroup'].endswith('/efs-diag-'+nonce+'.service/'+role),'producer observed cgroup')
        binary=observation['executable'];key=(*binary['device'],binary['metadata'][1],binary['generation'])
        check(binary['resolved']==argv[0] and observation['build']['source_digest']==inputs['source_digest'] and observation['build']['build_digest']==inputs['build_digest'],'producer executable source/build')
        check(binary['sha256']==observation['build']['binaries'][argv[0].rsplit('/',1)[1]],'producer executable hash mismatch')
        # OwnedChild uses a pinned executable descriptor, so bprm filename may
        # be /dev/fd/N. The independently hashed inode key remains mandatory.
        starts=[e for e in events if e['kind']=='EXEC' and e['pid']==pid]
        check(len(starts)==1 and (starts[0]['path']==argv[0] or re.fullmatch(r'/dev/fd/[0-9]+',starts[0]['path'])),'unexpected producer exec pathname')
        check(len(starts)==1 and tuple(starts[0]['exe_key'])==key,'producer executable identity not observed')
    for i,node in enumerate(cluster['nodes'],1):
        role='node'+str(i);check(node['role']==role and node['endpoint']=='127.0.0.1:'+str(plan['ports'][i-1]),'private node endpoint')
        check('--discovery-port' in plan['nodes'][role] and plan['nodes'][role][-1]=='0','discovery must be disabled')
        store=node['store'];check(store['path']==plan['root']+'/stores/'+role and store['fresh'] is True and store['inode']>1,'fresh private store')
        check(store==proof['fresh_stores'][role],'fresh store receipt mismatch')
        header=re.search(r'node (\d+) root=(\d+) salt=(\d+) groups=(\d+)',node['raft_status'])
        check(header and int(header[1])==i and int(header[2])==1 and int(header[3])==node['export_salt']>0,'export identity')
        groups={int(g):(int(hosted),int(voters,16),int(joint)) for g,hosted,voters,joint in re.findall(r'group (\d+) hosted=(\d+) .*?voters=(0x[0-9a-f]+) joint=(\d+)',node['raft_status'])}
        check(groups=={0:(1,7,0),2:(1,7,0)},'private cluster membership')
        salts.add(node['export_salt']);producer(node['producer'],role)
    check(len(salts)==1,'different export salts')
    devices={};mount_ids=set()
    for i,view in enumerate(views,1):
        role='client'+str(i);device=tuple(map(int,view['device'].split(':')))
        check(view['path']==plan['mounts'][i-1] and plan['clients'][role][1]=='127.0.0.1:'+str(plan['ports'][i-1]),'peer mount endpoint/path')
        check(view['mount_namespace']==mount_namespace and view['mount_id'] not in mount_ids and device not in devices,'peer mount identity')
        check(view['device'] not in proof['prelaunch_devices'],'peer device predates fresh campaign')
        mount_ids.add(view['mount_id']);devices[device]=view;producer(view['producer'],role)
    return devices,next(iter(salts))


def dependencies(proof,events,owners,mount_namespace,unresolved):
    devices,salt=validate(proof,events,owners,mount_namespace)
    creations={};consumers={}
    for event in events:
        if event['kind']!='FILE' or tuple(event['key'][:2]) not in devices:continue
        check(owners.get(event['pid'])==proof['owner_anchor'] and owners.get(event['tid'])==proof['owner_anchor'],'FUSE access outside admitted producer tree')
        key=tuple(event['key']);view=devices[key[:2]]
        check(event['magic']==0x65735546 and event['mntns']==mount_namespace and event['mount_id']==view['mount_id'],'unqualified FUSE view')
        check(key[3]==1 and key[2]>1,'unsupported FUSE object generation/inode')
        if event['op']=='ACCESS':
            path=event['path'].removesuffix(' (deleted)')
            check(path.startswith(view['path']+'/'),'peer path outside admitted view')
        if event['op']=='OPEN' and event.get('mode',0)&(1<<20):creations.setdefault(key[2],[]).append(event)
        if key in unresolved and (event['op'] in ('OPEN','MMAP') or event.get('mask',0)&4):consumers.setdefault(key,[]).append(event)
    rows=[]
    for key,uses in consumers.items():
        made=creations.get(key[2],[])
        check(len(made)==1,'missing/ambiguous private EFS creation')
        creation=made[0];check(tuple(creation['key'][:2])!=key[:2],'unproved local generated input')
        check(all(e['timestamp']>creation['timestamp'] for e in uses),'peer consumption precedes creation')
        rows.append(dict(category='generated-private-efs-peer-view',export_salt=salt,inode=key[2],kernel_generation=1,
                         created_event=creation,consumer_key=list(key),consumer_view=devices[key[:2]],
                         first_consumer_timestamp=min(e['timestamp'] for e in uses),consumer_events=len(uses)))
    return rows
