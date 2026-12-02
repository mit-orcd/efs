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
