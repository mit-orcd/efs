# private, never committed: one line per declaration attempt (= a dial that connected)
p = 'src/common/protocol.c'
s = open(p).read()
old = "    errno = 0;\n    int ks = "
assert s.count(old) == 2
s = s.replace(old, '    fprintf(stderr, "K395DIAL\\n");\n' + old)
open(p, 'w').write(s)
