"""Mount-namespace alias projection for conservative global retirement scans.

Host PID-namespace/boot identity must be independently admitted by the parent;
matching a container-local /proc/1 is not evidence that it is the host namespace.
No deletion authority is produced by this module.
"""
import re
from functools import lru_cache
from pathlib import PurePosixPath
from readiness import check


def mounts(text):
    rows=[]
    check(len(text)<=1024*1024,'mount table bound')
    for line in text.splitlines():
        fields=line.split();check(len(fields)>=10 and '-' in fields,'mount table schema')
        def unescape(value):return re.sub(r'\\([0-7]{3})',lambda m:chr(int(m[1],8)),value)
        root=PurePosixPath(unescape(fields[3]));point=PurePosixPath(unescape(fields[4]))
        check(root.is_absolute() and point.is_absolute() and '..' not in root.parts and '..' not in point.parts,'mount path')
        rows.append({'id':int(fields[0]),'device':fields[2],'root':root,'point':point})
    check(rows and len({r['id'] for r in rows})==len(rows),'mount denominator')
    return rows


def owner_location(owner_path,observer_mounts):
    path=PurePosixPath(owner_path)
    choices=[r for r in observer_mounts if path.is_relative_to(r['point'])]
    check(choices,'owner filesystem not found')
    m=max(choices,key=lambda r:len(r['point'].parts))
    check(path!=m['point'],'owner root itself is mounted')
    return m['device'],m['root']/path.relative_to(m['point'])


def project_aliases(device,owner_fs_path,namespace_mounts):
    """Return namespace paths reaching owner data and mount IDs holding subtrees.

    Covers aliases caused by an ancestor filesystem mount at a different path,
    and direct binds of the owner/subtrees. Refuse filesystem-root ambiguity.
    """
    aliases=[];holds=[]
    for m in namespace_mounts:
        if m['device']!=device:continue
        if owner_fs_path.is_relative_to(m['root']):
            aliases.append(m['point']/owner_fs_path.relative_to(m['root']))
        if m['root'].is_relative_to(owner_fs_path):holds.append(m['id'])
    for m in namespace_mounts:
        if any(m['point']==a or m['point'].is_relative_to(a) for a in aliases):holds.append(m['id'])
    return sorted(set(map(str,aliases))),sorted(set(holds))


@lru_cache(maxsize=4096)
def alias_parts(alias):
    path=PurePosixPath(alias)
    return path.anchor,path.parts

def refers_to_owner(target,aliases):
    # Compare normalized components without rebuilding every ancestor Path.
    # PurePosixPath still supplies the original '.', slash and '..' semantics.
    path=PurePosixPath(target.removesuffix(' (deleted)'));parts=path.parts
    for alias in aliases:
        anchor,prefix=alias_parts(alias)
        if path.anchor==anchor and parts[:len(prefix)]==prefix:return True
    return False
