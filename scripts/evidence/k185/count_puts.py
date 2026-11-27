#!/usr/bin/env python3
"""count_puts.py TREE: on a copy of the tree, never on the branch: make efs_rdcache_put_owned append one line per call
(`PO keyed|refused|base r=0|1`) to po-<tree name>.log beside the tree. Works on the base and on the fix."""
import pathlib, sys

tree = pathlib.Path(sys.argv[1]).resolve()
path = tree / 'src/client/read.c'
text = path.read_text()
start = text.index('int efs_rdcache_put_owned(efs_ino_t ino')
end = text.index('\n}\n', start) + 3
body = text[start:end]
log = ('FILE *po = fopen("%s", "a"); if (po) { fprintf(po, "PO %%s r=%%d\\n", why, r); fclose(po); }'
       % (tree.parent / f'po-{tree.name}.log'))
if 'ce.read_view.count' in body:
    old = '    return key ? rdcache_put_inner(ino, ci, buf, len, 1, key) : 0;\n'
    new = ('    const char *why = key ? "keyed" : "refused";\n'
           '    int r = key ? rdcache_put_inner(ino, ci, buf, len, 1, key) : 0;\n')
else:
    old = '    return rdcache_put_inner(ino, ci, buf, len, 1, 0);\n'
    new = '    const char *why = "base";\n    int r = rdcache_put_inner(ino, ci, buf, len, 1, 0);\n'
assert body.count(old) == 1, body
path.write_text(text[:start] + body.replace(old, new + '    ' + log + '\n    return r;\n') + text[end:])
