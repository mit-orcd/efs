"""Verify the current diagnostic process is inside its manifest-owned unit.

Read-only preflight; never starts/stops units or certifies post-exit cleanup.
"""
from pathlib import Path
import re
import subprocess

PROPERTIES = ('Id', 'ActiveState', 'ControlGroup', 'KillMode', 'SendSIGKILL',
              'TimeoutStopUSec', 'RuntimeMaxUSec', 'MemoryMax', 'Restart')
# 120 seconds scheduled startup + 1200 seconds suite + stop/drain margin.
RUNTIME_SECONDS = 1500
UNIT_PROPERTIES = ('KillMode=control-group', 'SendSIGKILL=yes',
                   'TimeoutStopSec=45s', 'RuntimeMaxSec=1500s')


def validate_snapshot(manifest, properties, membership):
    identity = manifest.get('identity', '')
    if not isinstance(identity, str) or not re.fullmatch(
            r'mac-continuous-diagnostic-[A-Za-z0-9-]+', identity):
        raise ValueError('diagnostic identity required')
    unit = identity.replace('mac-continuous-', 'efs-continuous-', 1)+'-coverage.service'
    if manifest.get('units', {}).get('efs1', {}).get('coverage') != unit:
        raise ValueError('manifest coverage unit mismatch')
    required = dict(Id=unit, ActiveState='active', KillMode='control-group',
                    SendSIGKILL='yes', TimeoutStopUSec='45s',
                    MemoryMax=str(250*1024*1024), Restart='no')
    if any(properties.get(k) != v for k, v in required.items()):
        raise ValueError('unit containment/resource properties mismatch')
    # systemctl human formatting for the exact configured 1500-second limit.
    if properties.get('RuntimeMaxUSec') not in ('25min', '1500s'):
        raise ValueError('diagnostic runtime limit mismatch')
    group = properties.get('ControlGroup')
    if group != '/system.slice/'+unit:
        raise ValueError('unexpected unit cgroup')
    lines = membership.splitlines()
    if len(lines) != 1 or lines[0] != '0::'+group:
        raise ValueError('current process is not in the exact unified unit cgroup')
    return dict(unit=unit, control_group=group, memory_max=250*1024*1024,
                runtime_seconds=RUNTIME_SECONDS, stop_seconds=45,
                scope='pre-launch membership only; post-exit emptiness not established')


def verify_current(manifest):
    # Validate identity before constructing any query; read only exact owned unit.
    identity = manifest.get('identity', '')
    if not isinstance(identity, str) or not re.fullmatch(
            r'mac-continuous-diagnostic-[A-Za-z0-9-]+', identity):
        raise ValueError('diagnostic identity required')
    unit = identity.replace('mac-continuous-', 'efs-continuous-', 1)+'-coverage.service'
    command = ['systemctl', 'show', unit]
    for key in PROPERTIES:
        command += ['-p', key]
    result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=2)
    if len(result.stdout) > 8192:
        raise ValueError('oversized unit reply')
    fields = {}
    for line in result.stdout.splitlines():
        key, value = line.split('=', 1)
        if key not in PROPERTIES or key in fields:
            raise ValueError('unexpected or duplicate unit property')
        fields[key] = value
    with Path('/proc/self/cgroup').open() as f:
        membership = f.read(4097)
    if len(membership) > 4096:
        raise ValueError('oversized cgroup membership')
    return validate_snapshot(manifest, fields, membership)
