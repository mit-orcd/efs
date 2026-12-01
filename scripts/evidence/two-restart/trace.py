#!/usr/bin/env python3
"""python3 trace.py <copy of a built tree>: add trace lines to the copy's client sources (evidence only; never the
product tree), then `make efs-fuse` there. Lines `km-trace:` in the mount log: every change of a member's down mark
(with the source line that made it), every member's mark when a stripe's proof or a PUT's reach fails, each PUT
attempt that missed a member (per slot: failed code, acknowledged), and each COMMIT that failed. Fails if an anchor
does not match exactly once."""
import re, sys
from pathlib import Path

root = Path(sys.argv[1]) / 'src/client'


def edit(name, changes):
    p = root / name
    s = p.read_text()
    for anchor, new in changes:
        assert s.count(anchor) == 1, (name, anchor)
        s = s.replace(anchor, new)
    p.write_text(s)


# node_cache.c: every assignment of node_down_until_ms, and a printer of all marks
p = root / 'node_cache.c'
s = p.read_text()
s, n = re.subn(r'g_client\.node_down_until_ms\[([^\]]+)\] = ([^;]+);',
               lambda m: ('do { int64_t kv_ = %s; if (kv_ || g_client.node_down_until_ms[%s]) fprintf(stderr, '
                          '"km-trace: mark port=%%u %%s line %%d\\n", (unsigned)g_client.nodes[%s].port, kv_ ? "down" : '
                          '"up", __LINE__); g_client.node_down_until_ms[%s] = kv_; } while (0);'
                          % (m.group(2), m.group(1), m.group(1), m.group(1))), s)
assert n >= 7, n
anchor = 'void efs_client_nodes_force_reprobe(void)\n{'
assert s.count(anchor) == 1
s = s.replace(anchor, '''void km_marks(const char *where, unsigned long long ino)
{
    char b[400];
    int at = 0;
    int64_t now = monotonic_ms();
    for (uint32_t i = 0; i < EFS_MAX_NODES && at < (int)sizeof(b) - 80; i++)
        if (g_client.nodes[i].port)
            at += snprintf(b + at, sizeof(b) - (size_t)at, " [port=%u down_ms=%lld streak=%u mute=%d]",
                           (unsigned)g_client.nodes[i].port,
                           (long long)(g_client.node_down_until_ms[i] > now ? g_client.node_down_until_ms[i] - now : 0),
                           (unsigned)g_client.node_fail_streak[i], (int)g_client.node_mute[i]);
    fprintf(stderr, "km-trace: marks at %s ino=%llu:%s\\n", where, ino, at ? b : " none");
}

''' + anchor)
p.write_text(s)
print('traced', n, 'mark assignments')

edit('data_commit.c', [
    ('static void stripe_log(const char *what, const struct stripe *s, int durable,\n'
     '                       const char *why, int rc)\n{\n',
     'void km_marks(const char *where, unsigned long long ino);\n'
     'static void stripe_log(const char *what, const struct stripe *s, int durable,\n'
     '                       const char *why, int rc)\n{\n    km_marks("stripe", (unsigned long long)s->ino);\n'),
    ('    efs_client_rpc_set_deadline_ms(saved);\n    pthread_mutex_lock(&j->group->mu);\n    j->done = 1;',
     '    if (j->rc != EFS_OK)\n        fprintf(stderr, "km-trace: commit to node %u failed rc=%d\\n", '
     '(unsigned)j->node, j->rc);\n'
     '    efs_client_rpc_set_deadline_ms(saved);\n    pthread_mutex_lock(&j->group->mu);\n    j->done = 1;'),
])
edit('write.c', [
    ('        refused |= *quota_mask;\n',
     '        refused |= *quota_mask;\n'
     '        if (rc != EFS_OK || !acked[0] || !acked[1] || !acked[2])\n'
     '            fprintf(stderr, "km-trace: put ino=%llu ci=%u attempt=%d rc=%d nodes=%u,%u,%u failed=%d,%d,%d "\n'
     '                    "acked=%d,%d,%d\\n", (unsigned long long)ino, chunk_index, attempt, rc, (unsigned)nodes[0],\n'
     '                    (unsigned)nodes[1], (unsigned)nodes[2], failed[0], failed[1], failed[2], acked[0], acked[1],\n'
     '                    acked[2]);\n'),
    ('                efs_client_nodes_force_reprobe();\n                continue;',
     '                { void km_marks(const char *where, unsigned long long ino); km_marks("reach", ino); }\n'
     '                efs_client_nodes_force_reprobe();\n                continue;'),
])
print('traced write.c and data_commit.c')
