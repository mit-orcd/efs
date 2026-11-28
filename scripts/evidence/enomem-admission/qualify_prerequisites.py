#!/usr/bin/env python3
"""Bounded real-Linux prerequisite probe inside a separately admitted user unit.

No workload, mount, payload deletion, sudo, or service creation. Only this unit's
supervisor leaf may be created. Missing host visibility or controllers is FAIL,
never permission to weaken the launcher. Run through the documented systemd unit.
"""
import json,os,re,sys
from pathlib import Path
from containment import Hierarchy
from linux_backend import LinuxCgroup,inventory


def main(nonce):
    if sys.platform!='linux' or not re.fullmatch('[0-9a-f]{32}',nonce):
        raise ValueError('Linux and exact nonce required')
    rows=Path('/proc/self/cgroup').read_text().splitlines()
    if len(rows)!=1 or not rows[0].startswith('0::'):
        raise ValueError('unified cgroup required')
    path=Path('/sys/fs/cgroup')/rows[0][3:].lstrip('/')
    if path.name!='efs-diag-'+nonce+'.service':
        raise ValueError('not the admitted nonce unit')
    result={'nonce':nonce,'hostname':os.uname().nodename,'kernel':os.uname().release,
            'uid':os.geteuid(),'cgroup':str(path),'gates':{},'full_campaign':'NOTRUN',
            'mounts_started':False,'payload_pruned':False}
    for name in ('cgroup.controllers','cgroup.subtree_control','cpu.max','memory.max','memory.swap.max','pids.max'):
        try:result[name]=(path/name).read_text().strip()
        except OSError as error:result[name]={'error':type(error).__name__}
    fs=None
    try:
        fs=LinuxCgroup(path,nonce)
        fs.mkdir('supervisor');fs.write('supervisor/cgroup.procs',str(os.getpid()))
        hierarchy=Hierarchy(fs,nonce,supervisor_precreated=True)
        hierarchy.create();hierarchy.verify()
        result['gates']['delegated_hierarchy']={'verdict':'PASS'}
    except Exception as error:
        result['gates']['delegated_hierarchy']={'verdict':'FAIL','error':str(error),'type':type(error).__name__}
    finally:
        if fs:fs.close()
    try:
        host={'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
              'pid_namespace':os.readlink('/proc/1/ns/pid')}
        proof=inventory(Path(__file__).resolve().parent,expected_host=host)
        result['gates']['global_inventory']={'verdict':'PASS' if proof['closure_proved'] else 'FAIL',
            'complete':proof['complete'],'closure_proved':proof['closure_proved'],'errors':proof['errors']}
    except Exception as error:
        result['gates']['global_inventory']={'verdict':'FAIL','error':str(error),'type':type(error).__name__}
    result['verdict']='PASS' if all(g['verdict']=='PASS' for g in result['gates'].values()) else 'FAIL'
    print(json.dumps(result,sort_keys=True),flush=True)
    return 0 if result['verdict']=='PASS' else 1


if __name__=='__main__':raise SystemExit(main(sys.argv[1]))
