"""write.c's publication units, for the tests that compile them."""


def block(s):
    a = s.index('/* ---- W77 · atomic publication units (client_internal.h)')
    return s[a:s.index('/* Append admission has no fallible', a)]


def gate(s):
    """The gate's declarations, which precede the REPORT code."""
    a = s.index('/* While up, unit_begin refuses')
    end = 'static __thread struct unit_gate *t_unit_gate;\n'
    return s[a:s.index(end, a) + len(end)]
