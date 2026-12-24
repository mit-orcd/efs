# private print, both trees: program reads that began while an upload of the file was open (put_win_busy), of all reads
import re
p = 'src/client/read.c'
s = open(p).read()
m = re.search(r'^int efs_client_read_open\([^;]+?\)\n\{\n', s, re.M)
assert m
s = s[:m.end()] + '''    { static unsigned long long all, beside; unsigned long long a = __atomic_add_fetch(&all, 1, __ATOMIC_RELAXED);
      unsigned long long b = put_win_busy(ino) ? __atomic_add_fetch(&beside, 1, __ATOMIC_RELAXED) : __atomic_load_n(&beside, __ATOMIC_RELAXED);
      if (a <= 32 || a % 500 == 0) fprintf(stderr, "k473-beside all=%llu beside=%llu\\n", a, b); }
''' + s[m.end():]
open(p, 'w').write(s)
