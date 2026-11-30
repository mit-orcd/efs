#!/usr/bin/env python3
"""K190: log lines behind a read of zeros and behind a refused commit. Patches three server files of a copy of a tree.

trace_hooks.py TREE (devel, or devel + K201; never commit the patched tree), then make efsd efs-fuse efs-mgmt
tests/faults/efsd there. Every member logs, with no other change:
  k201tr pack  pub=SEQ ino ci obj claim rc grp   the host packing one record of a REPORT (claim: the size it carries)
  k201tr apply ino ci obj claim rc grp           this member applying one publication
  k190busy SITE ino ci size [...]                publish.c refusing a publication with EBUSY: no-authority, no-lane,
                                                 open-append (watermark) or append-bar (bar)
  k190busy stage-commit ino ci size rc lane_local   a committed stage that could not be applied
Read with extend_reader.py or append_beside.py, K190_TRACE=DIR.
"""
import sys
from pathlib import Path

path = Path(sys.argv[1]) / 'src/server/raft_host.c'
text = path.read_text()


def after(anchor, add, count=1):
    global text
    assert text.count(anchor) == count, (anchor, text.count(anchor))
    text = text.replace(anchor, anchor + add)


def pack(rec, cmd, grp):
    return (f'efs_telemetry_log(0, "k201tr pack pub=%llu ino=%llu ci=%u obj=%llu claim=%llu rc=%d grp=%u\\n",\n'
            f'    (unsigned long long)(pubid ? pubid->seq : 0), (unsigned long long){rec}.ino, {rec}.chunk_index,\n'
            f'    (unsigned long long){rec}.chunk_generation,\n'
            f'    (unsigned long long)(rc == EFS_OK && clen ? rd64be({cmd} + 13) : 0), rc, (unsigned){grp});\n')


after('            rc = host_pub_pack(h, &recs[i], size, &hint, 1, cached, session, 0, cmd, &clen,\n'
      '                               &lg);\n', pack('recs[i]', 'cmd', 'lg'))
after('                    rc = host_pub_pack(h, &recs[j], size, &hint, 1, cached, session, 0,\n'
      '                                       u->cmd[u->n], &clen, &u->group[u->n]);\n',
      pack('recs[j]', 'u->cmd[u->n]', 'u->group[u->n]'))
APPLY = ('efs_telemetry_log(0, "k201tr apply ino=%llu ci=%u obj=%llu claim=%llu rc=%d grp=%u\\n",\n'
         '    (unsigned long long)p.ino, p.chunk_index, (unsigned long long)p.candidate_gen,\n'
         '    (unsigned long long)p.new_size, rc, (unsigned)group);\n')
after('                     efs_meta_apply_publish(h->kv, &p);\n', APPLY)
one = '        efs_meta_apply_publish(h->kv, &p);\n    /* Deleted inode'
assert text.count(one) == 1
text = text.replace(one, one.replace('    /* Deleted inode', '    ' + APPLY + '    /* Deleted inode'))
path.write_text(text)
print('patched', path)

# Which condition refuses a publication (append_beside.py): one line per refusal.
LOG = 'void efs_telemetry_log(int critical, const char *format, ...);\n'


def busy(rel, anchor, site, fields='', args=''):
    global text
    assert text.count(anchor) == 1, (rel, anchor, text.count(anchor))
    log = (f'return (efs_telemetry_log(0, "k190busy {site} ino=%llu ci=%u size=%llu{fields}\\n", '
           f'(unsigned long long)p->ino, p->chunk_index, (unsigned long long)p->new_size{args}), EFS_ERR_BUSY);')
    text = text.replace(anchor, anchor.replace('return EFS_ERR_BUSY;', log))


path = Path(sys.argv[1]) / 'src/meta/meta_apply/publish.c'
text = path.read_text()
busy('publish.c', 'if(rc==EFS_ERR_NOT_FOUND)return EFS_ERR_BUSY; /* cold bootstrap required */', 'no-authority')
busy('publish.c', 'if (cur.nopen && p->new_size > cur.watermark)\n                return EFS_ERR_BUSY;', 'open-append',
     ' nopen=%u watermark=%llu', ', (unsigned)cur.nopen, (unsigned long long)cur.watermark')
busy('publish.c', 'if (p->lane_local)\n            return EFS_ERR_BUSY;', 'no-lane')
busy('publish.c', 'if (ln.append_bar && p->new_size > ln.append_bar)\n        return EFS_ERR_BUSY;', 'append-bar',
     ' bar=%llu', ', (unsigned long long)ln.append_bar')
include = text.index('\n#include')
text = text[:include] + '\n' + LOG + text[include:]
path.write_text(text)
print('patched', path)

path = Path(sys.argv[1]) / 'src/meta/meta_apply/pub_stage.c'
text = path.read_text()
anchor = '    rc = publish_inner_as(kv, &p, &del, &self);\n'
assert text.count(anchor) == 1
text = text.replace(anchor, anchor + (
    '    if (rc != EFS_OK)\n'
    '        efs_telemetry_log(0, "k190busy stage-commit ino=%llu ci=%u size=%llu rc=%d lane_local=%d\\n",\n'
    '            (unsigned long long)p.ino, p.chunk_index, (unsigned long long)p.new_size, rc, (int)p.lane_local);\n'))
include = text.index('\n#include')
text = text[:include] + '\n' + LOG + text[include:]
path.write_text(text)
print('patched', path)
