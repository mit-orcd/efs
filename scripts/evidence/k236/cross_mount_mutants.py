#!/usr/bin/env python3
"""K236 review condition D1: each wired mode of tests/test_k236_cross_mount.py is shown red once against a mutant
of the behaviour it guards.

Run from the repository root of a built tree on a Linux gate host (FUSE, libfuse 3.17.4 or newer), TMPDIR private.
Each mutant is written into the source, the daemons and clients are rebuilt, the mode is run (it must fail), and
the file is restored; the last step rebuilds the unchanged tree. Prints RED with the failing assertion, or GREEN, per
mutant; exit status 1 if one is not as expected (a setup failure or a timeout is never an expected red) or does not
apply. Takes about 15 minutes."""
import pathlib, re, subprocess, sys

root = pathlib.Path(__file__).resolve().parents[3]
D = 'src/client/efs_fuse/delegation.c'
W = 'src/client/efs_fuse/write.c'
BUILD = ['make', '-j16', 'efsd', 'efs-fuse', 'efs-mgmt', 'tests/faults/efsd', 'tests/faults/fullwait-client',
         'tests/faults/symlink-replay-client']
# (mode, what the mutant takes away, [(file, old, new, occurrences), ...], what the mode must then be)
# The gate's two shared runs (Makefile): a mutant is run through the command line the gate uses.
SHARED = '--recovery --unknown-outcome --idle-requests'
CREATED = '--created-lost-reply --created-first-flush --created-commits --give-back-holds'
SERIES = '--cancel-stat --worker-pressure --open-pressure --independent-recall --lost-access-reply --metadata-revision'
MUTANTS = [
    ('', 'a write without cache rights is not committed inside the call',
     [(D, '        use->shared = !f->exclusive;', '        use->shared = 0;', 1)], 'red'),
    (SHARED, 'a fenced session counts as terminated without the attestation',
     [('src/meta/session.c', '    if (!attest)\n        return EFS_ERR_BUSY;', '    if (!attest)\n        return EFS_OK;', 1)], 'red'),
    (SERIES, 'a killed stat() is not noticed while parked',
     [(D, 'int interrupted = !stop && fuse_req_interrupted(p->req);', 'int interrupted = 0;', 2)], 'red'),
    (SERIES, 'a waiting stat() keeps its FUSE worker',
     [(D, '            rc = park_attr(b, &seen, &w, last);\n            break;', '            (void)park_attr;', 1)], 'red'),
    (SERIES, 'a waiting open() keeps its FUSE worker',
     [(D, 'rc = opening_call ? try_open_attach(f) : reconcile(f, 1, 0);', 'rc = reconcile(f, 1, 0);', 1)], 'red'),
    (SERIES, 'one recall worker for all files',
     [(D, '#define RECALL_WORKERS 4', '#define RECALL_WORKERS 1', 1)], 'red'),
    ('--lost-owner-replies', 'a lost grant or surrender reply is final',
     [(D, '    *waiting = rc == EFS_OK ? 2 : 1;\n    return rc;', '    *waiting = rc == EFS_OK ? 2 : 0;\n    return rc;', 1)], 'red'),
    (SERIES, 'no second look after a lost reply or an election',
     [(D, 'if (rc != EFS_OK && !(waiting && (rc == EFS_ERR_STALE || election_in_progress(rc)))) {', 'if (rc != EFS_OK) {', 1)], 'red'),
    ('--contended-recall', 'a lookup passes a recall the holder has not answered',
     [(D, '    if (v.barrier && v.phase == EFS_DELEG_PAUSED)\n        return rc;', '    if (v.barrier)\n        return rc;', 1)], 'red'),
    ('--failed-shared-append', 'a shared O_APPEND call that returned -1 keeps its reservation',
     [(W, '    if (staged && fi && (fi->flags & O_APPEND))\n        append_shared_begin();\n', '', 2)], 'red'),
    ('--failed-shared-write', 'a shared O_APPEND call that returned -1 keeps its reservation',
     [(W, '    if (staged && fi && (fi->flags & O_APPEND))\n        append_shared_begin();\n', '', 2)], 'red'),
    ('--failed-shared-append', 'the bytes of the failed O_APPEND call stay staged',
     [(W, '            efs_dcache_take_back(ino, off / cs, (off + len - 1) / cs + 1);\n', '', 1)], 'red'),
    (SHARED, 'a member answers a mount\'s question for recalls at once when it has none (W2: 40 requests per second)',
     [('src/server/raft_host.c', '#define HOST_DELEGATION_PARK_MS 900', '#define HOST_DELEGATION_PARK_MS 0', 1)], 'red'),
    (SERIES, 'the second read of the cache state after a stat() is not compared',
     [(D, '        return observable_view(&v) && v.revision == b->shared_revision ?\n            EFS_OK : EFS_ERR_STALE;', '        return EFS_OK;', 1)], 'red'),
    (CREATED, 'rights a create\'s open step gave stay with a mount that has no descriptor for them (D83)',
     [('src/client/efs_fuse/open.c', '            if (sent)\n                efs_delegation_abandon(ino, generation);\n', '', 1)], 'red'),
    (CREATED, 'a failed rights query in a new file\'s first flush is not asked again (D83)',
     [(D, '        if (!election_in_progress(rc))\n            break;\n        pthread_mutex_lock(&mu);\n        rc = efs_wait_cond(&w, &due->changed',
          '        break;\n        pthread_mutex_lock(&mu);\n        rc = efs_wait_cond(&w, &due->changed', 1)], 'red'),
    (CREATED, 'a second rights query for a file does not wait for the one that is telling the other group (D83)',
     [('src/server/raft_host.c', '        if (!busy) {\n            if (spare)\n                *(mine = spare) = file;',
       '        if (1) {\n            if (spare)\n                *(mine = spare) = file;', 1)], 'red'),
    (CREATED, 'a last close() during a worker pass of the file leaves no look after the close commit (K236 give-back)',
     [(D, '    if (f->scheduled) {\n        f->look_again = 1;', '    if (f->scheduled) {\n        ;', 1)], 'red'),
    (CREATED, 'the close commit gives back rights that are no longer the closing mount\'s (K236 give-back)',
     [('src/meta/delegation.c', '    if (rc != EFS_OK || state.phase != EFS_DELEG_EXCLUSIVE || !same_mount(&state.owner, holder) ||\n        state.barrier.seq',
       '    if (rc != EFS_OK ||\n        state.barrier.seq', 1)], 'red'),
    (CREATED, 'the close commit gives rights back that the other group was never told of (K236 give-back)',
     [('src/meta/delegation.c', '        state.barrier.seq || state.error || state.mirror_pending || state.reclaimed ||',
       '        state.barrier.seq || state.error || state.reclaimed ||', 1)], 'red'),
    (CREATED, 'no look at the rights after the close commit is known done (K236 give-back, lost close reply)',
     [('src/client/efs_fuse/open.c', '        efs_delegation_closed_edge(ino, owner->lease_generation);\n', '', 1)], 'red'),
    (CREATED, 'the look after the last close() is dropped while the worker queue is at its limit (K236 give-back)',
     [(D, '    } else {\n        f->references++;\n        f->scheduled = f->uncounted = 1;',
       '    } else if (queued < RECALL_WORKERS * 4) {\n        f->references++;\n        f->scheduled = f->uncounted = 1;', 1)], 'red'),
    ('--recall-before-looks', 'another mount\'s request waits behind the looks a mount has listed after close() (K236 give-back)',
     [(D, '        f->scheduled = f->uncounted = 1;\n        list_work(f, 1);', '        f->scheduled = f->uncounted = 1;\n        list_work(f, 0);', 1)], 'red'),
    ('--recall-before-looks', 'a request for a closed file does not move its listed look ahead (K236 give-back)',
     [(D, '    } else if (!stopping && f->work_at) {', '    } else if (0) {', 1)], 'red'),
]
# --unknown-outcome: a commit request that arrives after its call returned -1 is refused at apply
# (src/meta/meta_apply/publish.c) by more than one check, so no single removal turns the mode red. The failed call's
# discard retires its upload ticket (checked at two sites). Until that retire has arrived, and behind it: the
# newer-image compare and the base compare for an overwritten chunk, the content-epoch compare after a truncate.
P = 'src/meta/meta_apply/publish.c'
TICKET = [(P, '    if (state != EFS_PUT_TICKET_ADMITTED)\n        return EFS_ERR_STALE;\n    pub_stale_why', '    pub_stale_why', 1),
          (P, '            rc = efs_put_ticket_publish_item(kv, &ticket, ticket_key, ticket_val, &it[n]);\n'
              '        if (rc != EFS_OK) return rc;\n        n++;\n',
              '            rc = efs_put_ticket_publish_item(kv, &ticket, ticket_key, ticket_val, &it[n]);\n'
              '        if (rc == EFS_OK) n++;\n        rc = EFS_OK;\n', 1)]
BASE = [(P, '    if (!p->delta_len && expect != committed)\n        PUB_STALE(EFS_PUB_STALE_BASE_CAS);\n', '', 1)]
EPOCH = [(P, 'PUB_STALE(EFS_PUB_STALE_ROW_EPOCH);', ';', 1)]
OVERLAP = [(P, '                PUB_STALE(EFS_PUB_STALE_OVERLAP);\n', '                ;\n', 1)]   # what refuses the late O_APPEND record
LATE = [(P, '    if (rc)\n        PUB_STALE(EFS_PUB_STALE_LATE_IMAGE);\n', '', 1)]
MUTANTS += [
    (SHARED, 'a retired upload ticket still publishes (the other checks stand)', TICKET, 'green'),
    (SHARED, 'and no newer-image and no base compare: A\'s bytes over B\'s pwrite()', TICKET + LATE + BASE, 'red'),
    (SHARED, 'and no content-epoch compare: A\'s record after B\'s ftruncate()',
     TICKET + LATE + BASE + EPOCH, 'red'),
    (SHARED, 'and no span-overlap check: A\'s O_APPEND record over B\'s append', TICKET + LATE + BASE + EPOCH + OVERLAP, 'red'),
]
# The guard of the per-file REPORT snapshot (src/client/write.c): without it a close() of another thread that waited
# behind the failed call commits what the call left (the append-close case).
MUTANTS += [
    (SHARED, 'another thread\'s close() commits what a failed shared O_APPEND write() left',
     [('src/client/write.c', '        if (r && (t_shared_call == only_ino || !shared_call_locked(only_ino))) /* K236: as below */\n',
       '        if (r)\n', 1)], 'red'),
]
# The operator's attestation, and an offer of cache rights that another mount's access cancels. No mutant tried turns
# --cancel-regrant red (the three below stay green: the recall path gives the same bytes): it has no red-once.
ATTEST = [('src/meta/session.c', '    if (!attest)\n        return EFS_ERR_BUSY;', '    if (!attest)\n        return EFS_OK;', 1)]
KEPT = [('src/meta/delegation.c', '        } else if (s.phase == EFS_DELEG_OFFER && (!self || foreign))\n            shared(&s);\n',
         '        } else if (0)\n            shared(&s);\n', 1)]
ACKED = [('src/meta/delegation.c', '            if (foreign)\n                shared(&s);\n            else {',
          '            if (0)\n                shared(&s);\n            else {', 1)]
# What only the restart shows: the attestation is read back from the store by a member that was killed and restarted
# after it. Kept in memory instead, every member that applied it still answers, so the run without a restart passes.
MEMORY = [('src/meta/session.c',
           '    if (value[0] == SESSION_TERMINATED)\n        return EFS_OK;\n    if (!attest)\n        return EFS_ERR_BUSY;\n'
           '    value[0] = SESSION_TERMINATED;\n    return efs_kv_put(kv, key, len, value, 1);\n',
           '    static uint8_t kept[EFS_OPID_UUID_LEN];\n    static uint32_t kept_epoch;\n'
           '    if (kept_epoch == epoch && !memcmp(kept, uuid, sizeof(kept)))\n        return EFS_OK;\n'
           '    if (!attest)\n        return EFS_ERR_BUSY;\n'
           '    memcpy(kept, uuid, sizeof(kept));\n    kept_epoch = epoch;\n    return EFS_OK;\n', 1)]
MUTANTS += [
    ('--attestation-restart', 'the attestation is kept in memory, not in the store', MEMORY, 'red'),
    ('--members 6 --attestation', 'the attestation is kept in memory, not in the store', MEMORY, 'green'),
    ('--attestation-restart', 'a fenced session counts as terminated without the attestation', ATTEST, 'red'),
    ('--members 6 --attestation', 'a fenced session counts as terminated without the attestation', ATTEST, 'red'),
    ('--cancel-regrant', 'an unacknowledged offer of cache rights survives another mount\'s access', KEPT, 'green'),
    ('--cancel-regrant', 'and its late acknowledgement grants the rights beside the other mount\'s open file', KEPT + ACKED, 'green'),
    ('--cancel-regrant', 'a mount that opens does not ask for another mount\'s unacknowledged offer to end',
     [(D, '    if (opening && (v.phase == EFS_DELEG_OFFER || v.phase == EFS_DELEG_EXCLUSIVE))',
       '    if (opening && v.phase == EFS_DELEG_EXCLUSIVE)', 1)], 'green'),
]
only = sys.argv[1:]
bad = 0
touched = {}
try:
    for mode, what, edits, expect in MUTANTS:
        if only and (mode or 'default') not in only:
            continue
        label = f'{mode or "default"}: {what}'
        texts = {}
        for name, old, new, count in edits:
            path = root / name
            touched.setdefault(path, path.read_text())
            text = texts.get(path, touched[path])
            if text.count(old) != count:
                print(label, 'DID NOT APPLY', flush=True)
                texts = None
                break
            texts[path] = text.replace(old, new)
        if texts is None:
            bad += 1
            continue
        for path, text in texts.items():
            path.write_text(text)
        try:
            if subprocess.run(BUILD, cwd=root, capture_output=True).returncode:
                print(label, 'DID NOT BUILD', flush=True)
                bad += 1
                continue
            try:
                run = subprocess.run([sys.executable, 'tests/test_k236_cross_mount.py'] + mode.split(),
                                     cwd=root, capture_output=True, text=True, timeout=600)
                rc, out = run.returncode, run.stdout + run.stderr
            except subprocess.TimeoutExpired:
                rc, out = 'timeout', ''
            # A red that is a setup failure or a timeout shows nothing: the line says which assertion it was.
            # (a shared run ends with the name of the mode that failed: the mode's own assertion is the line before)
            done = re.findall(r'^PASS (\w+) \(one of', out, re.M)   # a shared run: the modes that passed before the red
            why = [line.strip() for line in out.splitlines() if 'Error' in line and 'failed in this run' not in line][-1:]
            ok = bool(rc) == (expect == 'red') and 'setup:' not in ''.join(why) and rc != 'timeout'
            print(label, f'RED (rc={rc}) {why[0][:700] if why else ""}{f" after PASS of {done}" if done else ""}' if rc else 'GREEN',
                  'as expected' if ok else 'NOT EXPECTED', flush=True)
            bad += not ok
        finally:
            for path in texts:
                path.write_text(touched[path])
finally:
    for path, orig in touched.items():
        path.write_text(orig)
    subprocess.run(BUILD, cwd=root, capture_output=True)
sys.exit(1 if bad else 0)
