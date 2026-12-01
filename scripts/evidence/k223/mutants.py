"""mutants.py TREE: each K223 mutant of a built tree's sources must fail its unit harness. Sources are restored."""
import os, subprocess, sys
from pathlib import Path
tree = Path(sys.argv[1]).resolve()
pool, net = 'src/server/peer_pool.c', 'src/common/network.c'
M = [
    ('handshake not shut', pool, '        shutdown(d->fd, SHUT_RDWR);\n', '        (void)d;\n'),
    ('exchange not shut', pool, '                shutdown(p->conn[s]->fd, SHUT_RDWR);\n', '                (void)p;\n'),
    ('stale socket shut', pool, ' && efs_conn_fd_matches(p->conn[s]))\n', ')\n'),
    ('handshake after stop', pool, '    int stop = __atomic_load_n(&g_stopping, __ATOMIC_ACQUIRE);\n', '    int stop = 0;\n'),
    ('checkout after stop', pool, '__atomic_load_n(&g_stopping, __ATOMIC_ACQUIRE) || !efs_net_remaining_ms(1)', '!efs_net_remaining_ms(1)'),
    ('late dial handed out', pool, '            if (__atomic_load_n(&g_stopping, __ATOMIC_ACQUIRE)) { /*', '            if (0) { /*'),
    ('waiters not woken', pool, '            pthread_cond_broadcast(&p->cv[k]);\n', '            (void)k;\n'),
    ('connect after stop', pool, '    if (__atomic_load_n(&g_stopping, __ATOMIC_ACQUIRE))\n        return NULL;\n    int fd = efs_connect_tcp',
     '    int fd = efs_connect_tcp'),
    ('stop never cleared', pool, '    __atomic_store_n(&g_stopping, 0, __ATOMIC_RELEASE);\n', ''),
    ('blocking receive restarts', net, '                if (!bounded && recv_wait_rest(fd, since))\n                    return -1;\n', ''),
    ('deadline receive restarts', net, '            remaining = recv_idle_left(fd, since, remaining);\n',
     '            { int idle = recv_timeout_ms(fd); if (idle > 0 && idle < remaining) remaining = idle; }\n'),
    ('progress keeps the old wait', net, '        got += (size_t)n;\n        since = 0;\n', '        got += (size_t)n;\n'),
]
def harness(rel):
    if rel == pool:
        return subprocess.run(['python3', 'tests/test_peer_pool_deadline.py'], cwd=tree, capture_output=True, timeout=120)
    subprocess.run('make -j16 tests/test_tcp_recv_timeout', shell=True, cwd=tree, check=True, capture_output=True)
    return subprocess.run(['./tests/test_tcp_recv_timeout'], cwd=tree, capture_output=True, timeout=120)
for rel in (pool, net):  # a harness that fails unmutated would "kill" every mutant
    assert harness(rel).returncode == 0, rel + ': the harness fails on the unmutated tree'
for name, rel, old, new in M:
    p = tree / rel
    good = p.read_text()
    assert good.count(old) == 1, name
    try:
        p.write_text(good.replace(old, new))
        r = harness(rel)
        why = [line for line in (r.stdout + r.stderr).decode(errors='replace').splitlines()
               if 'Assert' in line or 'error:' in line or 'FAIL' in line]
        print(name, 'killed' if r.returncode else 'SURVIVED', why[0][-140:] if why else '', flush=True)
    except subprocess.TimeoutExpired:
        print(name, 'killed (timeout)', flush=True)
    finally:
        p.write_text(good)
subprocess.run('make -j16 tests/test_tcp_recv_timeout', shell=True, cwd=tree, check=True, capture_output=True)
