#!/usr/bin/env python3
"""Stage one fresh continuous identity; never start services or grant leases.

Usage: prepare_continuous.py LOCAL IDENTITY BUILD_DIRECTORY
       [--diagnostic MODE] [--harness-source COMMIT]
LOCAL/build.json supplies the exact source and three binary hashes. Normal and
existing diagnostic modes require normal binaries. put-attribution alone requires
an explicit instrumentation-ON receipt plus independently hashed native reader.
Harness files default to that same committed revision. An explicit diagnostic-only
--harness-source COMMIT selects every harness (including the POSIX suite) from
one separately recorded exact revision; it never changes product identity.
Partial staging is recorded and cannot be repeated automatically under the same identity.
--diagnostic many-close requires mac-continuous-diagnostic-* and labels the
manifest attribution-only; only efs1/client-b will receive EFS_RPC_PROF=1.
The selected product source, binary hashes and staged harness bytes stay exact.
"""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time
from close_continuous import HOSTS, NAMES, validate

REPO = Path(__file__).resolve().parents[2]
HARNESSES = ('service.py', 'workload.py', 'retry_tracker.py', 'lease_writer.py',
             'store_usage.py', 'continuous_coverage.py', 'fixture_archive.py', 'deep_phase_only.py',
             'names_phase_only.py', 'diagnostic_lease.py', 'diagnostic_containment.py')
LOCAL_FILES = ('monitor.py', 'store_usage.py', 'snapshot_ring.py')


def ssh(host, command, data=None):
    return subprocess.run(['ssh', '-o', 'ConnectTimeout=8', host, command],
                          input=data, capture_output=True, check=True, timeout=60).stdout


def committed(source, name):
    return subprocess.run(['git', 'show', source+':'+name], cwd=REPO,
                          capture_output=True, check=True).stdout


def diagnostic_metadata(mode='many-close'):
    if mode == 'put-attribution':
        from put_attribution import metadata
        return metadata()
    if mode == 'names-phase-only':
        from names_phase_only import metadata
        return metadata()
    if mode == 'deep-phase-only':
        from deep_phase_only import metadata
        return metadata()
    return dict(enabled=True, mode='many-close', host='efs1', service='client-b',
                environment={'EFS_RPC_PROF': '1'}, acceptance='attribution-only')


def validate_diagnostic(m):
    if isinstance(m.get('diagnostic'), dict) and m['diagnostic'].get('mode') == 'put-attribution':
        from put_attribution import validate_manifest
        validate_manifest(m)
    elif 'instrumentation_build' in m:
        raise ValueError('instrumentation build requires PUT attribution mode')
    diagnostic_identity = m['identity'].startswith('mac-continuous-diagnostic-')
    if 'diagnostic' not in m:
        if diagnostic_identity:
            raise ValueError('diagnostic identity requires explicit metadata')
        return
    if (not diagnostic_identity or not isinstance(m['diagnostic'], dict) or m['diagnostic'] != diagnostic_metadata(m['diagnostic'].get('mode')) or
            m['diagnostic'].get('enabled') is not True):
        raise ValueError('invalid diagnostic mode or scope')


def validate_harness_source(m):
    source = m.get('harness_source')
    if not isinstance(source, str) or not re.fullmatch(r'[0-9a-f]{40}', source):
        raise ValueError('exact harness source required')
    validate_diagnostic(m)
    if source != m['source'] and 'diagnostic' not in m:
        raise ValueError('separate harness source requires diagnostic mode')


def manifest(build, identity, directory, diagnostic=None, *, harness_source=None):
    if not re.fullmatch(r'mac-continuous-[A-Za-z0-9-]+', identity):
        raise ValueError('invalid fresh continuous identity')
    if not re.fullmatch(r'/data1/efs/evidence/[A-Za-z0-9_/-]+', directory) or '..' in Path(directory).parts:
        raise ValueError('invalid build directory')
    if not re.fullmatch(r'[0-9a-f]{40}', build['source']):
        raise ValueError('exact source required')
    hashes = build['hashes']
    if set(hashes) != {'efsd', 'efs-fuse', 'efs-mgmt'} or any(
            not re.fullmatch(r'[0-9a-f]{64}', value) for value in hashes.values()):
        raise ValueError('exact binary hashes required')
    if diagnostic == 'put-attribution':
        from put_attribution import validate_build
        validate_build(build)
    elif (build.get('probe') is not None or build.get('fault_scope') != 'none; normal binaries'
          or build.get('build_variant') is not None or build.get('compile_definitions')):
        raise ValueError('continuous deployment requires normal binaries')
    if harness_source is not None and diagnostic is None:
        raise ValueError('explicit harness source requires diagnostic mode')
    prefix = identity.replace('mac-continuous-', 'efs-continuous-', 1)
    m = dict(identity=identity, source=build['source'],
             harness_source=build['source'] if harness_source is None else harness_source, mode='continuous', end=None,
             remote_root='/data1/efs/evidence/'+identity, hosts=list(HOSTS),
             binaries=hashes, services_started=False,
             units={h: {n: prefix+'-'+n+'.service' for n in NAMES[h]} for h in HOSTS},
             guards=dict(mac_free=100*1024**3, data_free=5*1024**3,
                         os_free=1024**3, mem_available_kib=200*1024,
                         store_limit=6*1024**3, lease_seconds=90),
             quota='2G', memory_max=dict(node='512M', client='250M', workload='250M', coverage='250M'))
    if diagnostic is not None:
        if diagnostic not in ('many-close', 'deep-phase-only', 'put-attribution', 'names-phase-only'):
            raise ValueError('unknown diagnostic mode')
        m['diagnostic'] = diagnostic_metadata(diagnostic)
        if diagnostic == 'put-attribution':
            m['instrumentation_build'] = build
    validate(m)
    validate_harness_source(m)
    return m


def prepare(local, identity, directory, remote=ssh, read_source=committed, *, diagnostic=None, harness_source=None):
    local = Path(local).resolve()
    build = json.loads((local/'build.json').read_text())
    m = manifest(build, identity, directory, diagnostic, harness_source=harness_source)
    for name in ('prepare-attempt.json', 'prepared.json', 'run.json'):
        if (local/name).exists():
            raise ValueError('existing attempt: inspect; never restage or restart')
    # Validate every byte and prerequisite before creating any remote path.
    files = {name: read_source(m['harness_source'], 'scripts/soak/'+name) for name in set(HARNESSES+LOCAL_FILES)}
    files['posix/posix_suite.py'] = read_source(m['harness_source'], 'tests/posix/posix_suite.py')
    if diagnostic == 'put-attribution':
        for name in ('put_attribution.py', 'put_phase_snapshot.py'):
            files[name] = read_source(m['harness_source'], 'scripts/soak/'+name)
    binaries = {}
    for name, digest in m['binaries'].items():
        data = remote('efs1', 'sudo -n -u efs cat '+directory+'/'+name)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('binary hash mismatch: '+name)
        binaries[name] = data
    if diagnostic == 'put-attribution':
        data = remote('efs1', 'sudo -n -u efs cat '+directory+'/put-phase-read')
        if not data.startswith(b'\x7fELF') or hashlib.sha256(data).hexdigest() != build['reader']['sha256']:
            raise ValueError('reader ELF/hash mismatch')
        binaries['put-phase-read'] = data
        files['bin/put-phase-read'] = data
    r = m['remote_root']
    for host in HOSTS:
        remote(host, 'test ! -e '+r)
    m['harness_hashes'] = {n: hashlib.sha256(b).hexdigest() for n,b in files.items()}
    receipt = dict(source=m['source'], harness_source=m['harness_source'],
                   harness_hashes=m['harness_hashes'], remote_root=r, time=time.time(), state='STAGING', hosts=[])
    if 'diagnostic' in m:
        receipt['diagnostic'] = m['diagnostic']
    # Exclusive claim also prevents concurrent controllers using this local root.
    with (local/'prepare-attempt.json').open('x') as f:
        json.dump(receipt, f)
    try:
        for host in HOSTS:
            # mkdir without -p is an exclusive remote identity claim.
            remote(host, 'sudo -n mkdir '+r+' && sudo -n chown efs:efs '+r)
            remote(host, 'sudo -n -u efs mkdir '+ ' '.join(r+'/'+n for n in ('bin','store','mount-a','mount-b','posix')))
            payloads = {n: files[n] for n in HARNESSES}
            if diagnostic == 'put-attribution':
                payloads.update({n: files[n] for n in ('put_attribution.py', 'put_phase_snapshot.py')})
            payloads['posix/posix_suite.py'] = files['posix/posix_suite.py']
            payloads.update({'bin/'+n:b for n,b in binaries.items()})
            payloads['lease.json'] = b'{"valid_until":0,"allow_write":false}\n'
            for name, data in payloads.items():
                remote(host, 'sudo -n -u efs tee '+r+'/'+name+' >/dev/null', data)
                actual = remote(host, 'sha256sum '+r+'/'+name).decode().split()[0]
                if actual != hashlib.sha256(data).hexdigest():
                    raise ValueError('staged hash mismatch: '+host+'/'+name)
            remote(host, 'sudo -n chmod 755 '+ ' '.join(r+'/bin/'+n for n in binaries))
            remote(host, 'sudo -n -u efs tee '+r+'/prepared.json >/dev/null', json.dumps(m).encode())
            receipt['hosts'].append(host)
        for name in LOCAL_FILES:
            with (local/name).open('xb') as f:
                f.write(files[name])
        m['prepared_at'] = time.time()
        with (local/'prepared.json').open('x') as f:
            json.dump(m, f, indent=2)
        receipt['state'] = 'PREPARED_NO_SERVICES'
        return m
    except BaseException:
        receipt['state'] = 'PARTIAL_INSPECT_REQUIRED'
        raise
    finally:
        (local/'prepare-attempt.json').write_text(json.dumps(receipt, indent=2)+'\n')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('local')
    parser.add_argument('identity')
    parser.add_argument('directory')
    parser.add_argument('--diagnostic', choices=('many-close', 'deep-phase-only', 'put-attribution', 'names-phase-only'))
    parser.add_argument('--harness-source', help='exact diagnostic-only harness commit; defaults to product source')
    args = parser.parse_args()
    print(json.dumps(prepare(args.local, args.identity, args.directory, diagnostic=args.diagnostic, harness_source=args.harness_source)))
