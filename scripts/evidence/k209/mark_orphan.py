#!/usr/bin/env python3
"""mark_orphan.py: a late PREPARE of the mark after the publication's last TXN_RETIRE. With the K209 rule no stage is
written with it, so recovery (which skips a mark whose decision it can read) leaves it. What does the next ftruncate()
get?

mark_orphan.py patch TREE: evidence only, never merged. Extends the test's hook in TREE/src/server/raft_host.c: after
the repeated record PREPARE it proposes TXN_RETIRE and then the mark's PREPARE again. Then build tests/faults/efsd.
mark_orphan.py run, from that tree: runs tests/test_k209_late_prepare.py, holds the shrink back 20 s, prints the
ftruncate() result and the members' lines. The test itself then fails as inconclusive (the shrink was late): expected."""
import os, runpy, sys, time
from pathlib import Path

HOOK = r'''            if (frc == EFS_OK) {
                uint8_t pin[EFS_PUB_PIN_LEN];
                host_txn_retire(h, &t, ish);
                efs_meta_pub_pin_encode(row.generation, p.content_epoch, p.new_size, pin);
                frc = efs_kv_key_inode(ish, u->ino, key, &klen);
                if (frc == EFS_OK)
                    frc = host_prep_raw_pack(cmd, &clen, EFS_TXN_PUBLISH, &t, &parts, key, klen, pin, sizeof(pin));
                if (frc == EFS_OK)
                    frc = host_propose_wait(h, efs_raft_shard_group(ish), cmd, clen, hint);
                fprintf(stderr, "raft-host: K209 mark: proposed again after TXN_RETIRE rc=%d\n", frc);
            }
'''
ANCHOR = '            /* sync: test-only fault or debug hook */\n            fprintf(stderr, "raft-host: K209 fault: PREPARE proposed again '


def patch(tree):
    path = Path(tree) / 'src/server/raft_host.c'
    text = path.read_text()
    assert text.count(ANCHOR) == 1, 'the hook moved'
    path.write_text(text.replace(ANCHOR, HOOK + ANCHOR))
    print('patched', path)


def run():
    root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(root / 'tests'))
    import k33_daemons as k
    real, stop_all = os.ftruncate, k.Cluster.stop_all

    def late_ftruncate(fd, size):
        if size != 1 << 20:
            return real(fd, size)
        time.sleep(20)  # not a wait for an event: the time recovery gets to clear the mark is the setup
        start = time.monotonic()
        try:
            real(fd, size)
            print('mark: ftruncate() 0 after %.2f s' % (time.monotonic() - start), flush=True)
        except OSError as e:
            print('mark: ftruncate() %s after %.2f s' % (e.strerror, time.monotonic() - start), flush=True)
            raise

    def lines_then_stop(cluster):
        for i in cluster.ports:
            for line in cluster.last_run(i).splitlines():
                if any(x in line for x in ('K209 ', 'truncate-pin-finish', 'txn-recover', 'txn-sweep', 'kind=1 rc=0')):
                    print('member %d: %s' % (i, line))
        stop_all(cluster)

    os.ftruncate, k.Cluster.stop_all = late_ftruncate, lines_then_stop
    runpy.run_path(str(root / 'tests/test_k209_late_prepare.py'), run_name='__main__')


if __name__ == '__main__':
    patch(sys.argv[2]) if sys.argv[1] == 'patch' else run()
