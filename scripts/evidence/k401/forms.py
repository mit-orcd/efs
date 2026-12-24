#!/usr/bin/env python3
"""The read-ahead forms of K401 side by side in the unit (tests/test_k401_prefetch.py, table mode). Sketches, not
product code: each form is this tree with a few lines replaced in a temporary copy."""
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[3]
BASE = '3943e740fa'  # the tree the sketches replace lines of
DEVEL = '8bfa61d6de:src/client/read.c'  # devel's sequential state, on this branch's headers


def sub(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def w16(t):
    sub_in(t, 'src/client/read.c', 'w = 8 * (uint64_t)size', 'w = 16 * (uint64_t)size')


def c8(t):
    sub_in(t, 'src/client/client_internal.h', '#define EFS_READ_SEQ_CURSORS 4', '#define EFS_READ_SEQ_CURSORS 8')


def gap(t, repeats=1, nearest=False):
    """A new cursor keeps the gap from the read before it; a read at exactly end + gap continues it, and the
    prefetch then takes the next positions of that stride, not the bytes between."""
    sub_in(t, 'src/client/client_internal.h', 'uint64_t end, used; uint32_t last;',
           'uint64_t end, used, gap; uint32_t last, seen;')
    sub_in(t, 'src/client/read.c', 'static __thread int t_seq_answer; /* that request\'s answer; -1 not asked yet */',
           'static __thread int t_seq_answer; /* that request\'s answer; -1 not asked yet */\n'
           'static __thread uint32_t t_seq_step; /* chunks between this stride\'s reads; 0 none */')
    sub_in(t, 'src/client/read.c', '        return t_seq_answer;\n    /* A cursor\'s window',
           '        return t_seq_answer;\n    t_seq_step = 0;\n    /* A cursor\'s window')
    # after plain continuation: equally spaced streams read in turn would otherwise take each other's cursor
    sub_in(t, 'src/client/read.c', '    if (hit < 0) {\n        /* A free cursor',
           '    for (i = 0; i < EFS_READ_SEQ_CURSORS && hit < 0; i++)\n'
           '        if (q->c[i].used && q->c[i].gap && off == q->c[i].end + q->c[i].gap && size == q->c[i].last) {\n'
           '            uint32_t cs = data_chunk_size();\n'
           '            hit = i;\n'
           '            if (size <= cs && !((q->c[i].gap + size) % cs))\n'
           '                t_seq_step = (uint32_t)((q->c[i].gap + size) / cs);\n'
           '            if (++q->c[i].seen < ' + str(repeats) + ') {\n'
           '                quiet = 1;\n'
           '                t_seq_step = 0;\n'
           '            }\n'
           '        }\n'
           '    if (hit < 0) {\n        /* A free cursor')
    sub_in(t, 'src/client/read.c', '    i = hit >= 0 ? hit : old;\n',
           '    i = hit >= 0 ? hit : old;\n'
           '    if (hit < 0) { /* the gap from the read before this one */\n'
           '        int j, mru = -1;\n'
           '        for (j = 0; j < EFS_READ_SEQ_CURSORS; j++)\n'
           '            if (q->c[j].used && ' + ('off > q->c[j].end && (mru < 0 || q->c[j].end > q->c[mru].end)'
                                       if nearest else '(mru < 0 || q->c[j].used > q->c[mru].used)') + ')\n'
           '                mru = j;\n'
           '        q->c[i].gap = mru >= 0 && off > q->c[mru].end ? off - q->c[mru].end : 0;\n'
           '        q->c[i].seen = 0;\n'
           '    }\n')
    sub_in(t, 'src/client/read.c', 'static void prefetch_ahead(efs_ino_t ino, uint32_t from_ci, uint64_t file_size)\n{',
           'static void prefetch_ahead(efs_ino_t ino, uint32_t from_ci, uint64_t file_size)\n{\n'
           '    uint32_t step = t_seq_step ? t_seq_step : 1;')
    sub_in(t, 'src/client/read.c', '        uint32_t ci = from_ci + i;\n', '        uint32_t ci = from_ci + i * step;\n')
    sub_in(t, 'src/client/read.c', '    next_ci = (uint32_t)((end_off + cs - 1) / cs);\n',
           '    next_ci = (uint32_t)((end_off + cs - 1) / cs);\n'
           '    if (t_seq_step)\n'
           '        next_ci += t_seq_step - 1;\n')
    # prefetch_ahead and maybe_prefetch come before the state in read.c
    read = t / 'src/client/read.c'
    text = read.read_text()
    decl = 'static __thread uint32_t t_seq_step; /* chunks between this stride\'s reads; 0 none */\n'
    text = sub(text, decl, '')
    read.write_text(sub(text, '#define EFS_READ_PREFETCH_DEPTH 16u\n', '#define EFS_READ_PREFETCH_DEPTH 16u\n' + decl))
    sub_in(t, 'src/client/read.c', '    int i, hit = -1, old = 0, fresh = -1, nfresh = 0;',
           '    int i, hit = -1, old = 0, fresh = -1, nfresh = 0, quiet = 0;')
    sub_in(t, 'src/client/read.c', '    q->c[i].confirmed = hit >= 0;', '    q->c[i].confirmed = hit >= 0 && !quiet;')
    sub_in(t, 'src/client/read.c', 'return t_seq_answer = hit >= 0 || off == 0;',
           'return t_seq_answer = !quiet && (hit >= 0 || off == 0);')


def newest(t):
    """All cursors never continued: the newcomer takes the newest of them, not the oldest."""
    sub_in(t, 'src/client/read.c', '        if (q->c[old].used && nfresh >= 2)\n            old = fresh;\n',
           '        if (q->c[old].used && nfresh >= 2)\n            old = fresh;\n'
           '        if (nfresh == EFS_READ_SEQ_CURSORS)\n'
           '            for (i = 0; i < EFS_READ_SEQ_CURSORS; i++)\n'
           '                if (q->c[i].used > q->c[old].used)\n'
           '                    old = i;\n')


def aged(t):
    """newest, but a never-continued cursor that 2 x cursors reads have passed by goes first."""
    newest(t)
    sub_in(t, 'src/client/read.c', '                    old = i;\n    }\n',
           '                    old = i;\n'
           '        for (i = 0; i < EFS_READ_SEQ_CURSORS; i++)\n'
           '            if (q->c[i].used && !q->c[i].confirmed && q->tick - q->c[i].used >= 2 * EFS_READ_SEQ_CURSORS &&\n'
           '                (q->tick - q->c[old].used < 2 * EFS_READ_SEQ_CURSORS || q->c[old].confirmed ||\n'
           '                 q->c[i].used < q->c[old].used))\n'
           '                old = i;\n'
           '    }\n')


def sub_in(t, name, old, new):
    (t / name).write_text(sub((t / name).read_text(), old, new))


def gap2(t):
    gap(t, repeats=2)


def near(t):
    gap(t, nearest=True)


def gap2near(t):
    gap(t, repeats=2, nearest=True)


FORMS = [('devel', None), ('today (w8 c4)', ()), ('w16 c4', (w16,)), ('newest', (newest,)),
         ('newest w16', (newest, w16)), ('newest aged', (aged,)), ('newest aged w16', (aged, w16)),
         ('c8', (c8,)), ('c8 w16', (c8, w16)), ('c8 newest', (c8, newest)), ('c8 aged', (c8, aged)),
         ('c8 gap', (c8, gap)), ('c8 gap twice', (c8, gap2)), ('c8 gap nearest', (c8, near)),
         ('c8 gap twice nearest', (c8, gap2near)), ('c8 newest gap twice nearest', (c8, newest, gap2near)),
         ('c8 aged gap nearest', (c8, aged, near)), ('c8 aged gap twice nearest', (c8, aged, gap2near))]
rows = {}
for form, edits in FORMS:
    with tempfile.TemporaryDirectory(prefix='efs-k401-forms-') as d:
        t = Path(d)
        tar = subprocess.check_output(['git', '-C', str(root), 'archive', BASE, 'tests', 'src', 'include'])
        subprocess.run(['tar', '-x', '-C', str(t)], input=tar, check=True)
        if edits is None:
            (t / 'src/client/read.c').write_bytes(subprocess.check_output(['git', '-C', str(root), 'show', DEVEL]))
        for edit in edits or ():
            edit(t)
        out = subprocess.check_output(['python3', str(t / 'tests/test_k401_prefetch.py')],
                                      env=dict(os.environ, EFS_K401_TABLE='1'), text=True)
    for line in out.splitlines():
        f = line.split()
        if line.split()[1:2] == ['#'] and edits == ():
            print('need:', line.split('; ')[1])
        if not line.startswith(('ok', 'FAIL')):
            rows.setdefault(f[0], {})[form] = '%s / %s' % (f[1], f[2])
print('| fetches / waited | ' + ' | '.join(rows) + ' |')
print('|---' * (len(rows) + 1) + '|')
for form, _ in FORMS:
    print('| %s | %s |' % (form, ' | '.join(v[form] for v in rows.values())))
