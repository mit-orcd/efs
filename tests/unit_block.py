"""write.c's publication units, for the tests that compile them."""


def block(s):
    a = s.index('/* ---- W77 · atomic publication units (client_internal.h)')
    return s[a:s.index('/* Append admission has no fallible', a)]


def gate(s):
    """The declarations that precede the REPORT code: the carried and held unit rows, then the gate."""
    r = s.index('/* A unit the REPORT carries whole. */')
    rows = s[r:s.index('static int report_units_shape(', r)]
    a = s.index('/* While up, unit_begin refuses')
    end = 'static __thread __attribute__((unused)) int t_shape_capped; /* K190 piece C: the last shape held a whole file for the cap */\n'
    return rows + s[a:s.index(end, a) + len(end)]

def k403_lost_defs(s):
    """K403 (b) helpers the publication block calls from outside it: the scan-generation bump and the deferred lost-byte names."""
    a = s.index('/* K403 (b): every move of work')
    b = s.index('struct pub_queued {', a)
    c = s.index('/* K403 (b): the inodes whose lost byte')
    d = s.index('static void report_release(', c)
    return s[a:b] + s[c:d]
