"""Throwaway build only: the U1 flush hold stays armed, so that every flush attempt of the named chunk is held (each
up to its own 8 s or its caller's deadline) until the hold file is removed. With the argument `long` an attempt is not
ended after 8 s: only the release or its caller's deadline ends it. Run from the root of a copy of the tree, then make
tests/faults/fullwait-client."""
import sys
from pathlib import Path
p = Path('src/client/write.c')
s = p.read_text()
for a, b in (('if (!match || strcmp(selected, phase) || target != ci || unlink(path))\n        return EFS_OK;\n    int fd',
              'if (!match || strcmp(selected, phase) || target != ci)\n        return EFS_OK;\n    int fd'),
             ('int mark = open(ready, O_CREAT | O_EXCL | O_WRONLY, 0600);',
              'int mark = open(ready, O_CREAT | O_WRONLY, 0600);'),
             ('now.tv_nsec / 1000000 + 8000;',
              'now.tv_nsec / 1000000 + %d;' % (600000 if sys.argv[1:] == ['long'] else 8000))):
    assert s.count(a) == 1, (a, s.count(a))
    s = s.replace(a, b)
p.write_text(s)
print('stick applied')
