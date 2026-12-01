"""K212 follow-up 1(a), evidence only: add read-cache prints to a SCRATCH copy of the tree (never commit the result),
then build it and run writer_image_probe.py there. Run at the scratch tree's root."""
p = 'src/client/read.c'
s = open(p).read()


def sub(a, b):
    global s
    assert s.count(a) == 1, (a, s.count(a))
    s = s.replace(a, b)


def say(fmt, args):
    return f'fprintf(stderr, "k212-trace {fmt}\\n", {args});'


sub('    e->published = published;\n', '    e->published = published;\n    ' +
    say('put ci=%u owned=%d marked=%d key=%llx', 'ci, owned, published != 0, (unsigned long long)tg') + '\n')
sub('    return key ? rdcache_put_inner(ino, ci, buf, len, 1, key, 0) : 0;\n',
    '    ' + say('writer-image ci=%u view=%u key=%llx', 'ci, ce.read_view.count, (unsigned long long)key') +
    '\n    return key ? rdcache_put_inner(ino, ci, buf, len, 1, key, 0) : 0;\n')
sub('    if (acq == 0) {\n', '    if (acq == 0) {\n        ' +
    say('worker-hit ci=%u marked=%d key=%llx spans=%u', 'job->ci, published != 0, (unsigned long long)cached_key, '
        'cached_view.ndelta') + '\n')
for fn, copy in (('int efs_rdcache_copy(', '        memcpy(dst, e->data + off, len);\n'),
                 ('void *efs_rdcache_pin(', '        e->pins++;\n')):
    at = s.index(fn)
    hit = s.index(copy, at)
    s = s[:hit] + '        ' + say('serve ci=%u key=%llx', 'ci, (unsigned long long)tg') + '\n' + s[hit:]
sub('    if (obs)\n        *obs = ce;\n    if (have_obs)\n        *have_obs = published;\n    /* Hole, not a GET.',
    '    ' + say('fetch ci=%u spans=%u view=%u', 'ci, ce.ndelta, ce.read_view.count') +
    '\n    if (obs)\n        *obs = ce;\n    if (have_obs)\n        *have_obs = published;\n    /* Hole, not a GET.')
open(p, 'w').write(s)
