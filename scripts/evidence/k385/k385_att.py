# K385: run from the root of a throwaway tree (never commit the result): makes the client log each PUT
# attempt (`put-att`) and the mask handed to degraded_record, then `make efs-fuse`.
import pathlib
p = pathlib.Path('src/client/write.c')
s = p.read_text()
def add(after, text):
    global s
    assert s.count(after) == 1, after
    s = s.replace(after, after + text)
add("        efs_put_phase_end(attempt_phase,rc);\n",
    '        fprintf(stderr, "put-att ino=%llu ci=%u attempt=%d rc=%d acked=%d%d%d failed=%d%d%d un=%x resent=%d\\n",\n'
    '                (unsigned long long)ino, chunk_index, attempt, rc, acked[0], acked[1], acked[2],\n'
    '                failed[0], failed[1], failed[2], *unreachable_mask, resent);\n')
add('    degraded_why(failed, why, sizeof(why));\n',
    '    fprintf(stderr, "put-att ino=%llu ci=%u degraded missing=%x failed=%d\\n",\n'
    '            (unsigned long long)ino, chunk_index, missing, failed);\n')
p.write_text(s)
