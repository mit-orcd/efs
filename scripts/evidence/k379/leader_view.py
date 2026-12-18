"""Parse supplied efs-mgmt status text for a K379 trial view. No I/O.

Use parse(rc, text, members=4) or members=6. The caller binds the result
to independently observed run and cluster identities. Leaders and terms
are keyed by integer group, reporters retain their order in the output.
"""
import re


HEADER = 'Metadata leader placement (self-reported):'
VOTERS = {0: (1, 2, 3), 2: (2, 3, 4)}


def parse(rc, text, *, members):
    """Require a complete self-reported placement from the default topology."""
    if type(members) is not int or members not in (4, 6):
        raise ValueError('expected four or six members')
    if type(rc) is not int or rc != 0:
        raise ValueError('status failed')
    if not isinstance(text, str) or not text.endswith('\n') or '\x00' in text:
        raise ValueError('invalid or truncated status')
    lines = text[:-1].split('\n')
    if lines.count(HEADER) != 1:
        raise ValueError('need exactly one placement section')
    at = lines.index(HEADER)
    # Earlier storage and version sections also print "node N:" lines.
    # They are not member reports. Do not accept stray placement claims.
    for line in lines[:at]:
        if line.lstrip().startswith(('trunc_pending', 'trunc_unswept')):
            raise ValueError('unexpected gc-status evidence before placement')
        if re.match(r'\s*(?:Metadata leader placement|leaders:|node \d+: leads\b|group \d+: (?:no leader|leader claim))', line):
            raise ValueError('unexpected placement evidence before header')
    section = lines[at + 1:]
    # status_leader_placement is followed only by the optional contacted-node state.
    if section and re.fullmatch(r'Node \S+:[0-9]+ state: (?:active|unknown)', section[-1]):
        section.pop()
    if len(section) != members + 1:
        raise ValueError('incomplete or extra placement records')

    reporters, leaders, terms = [], {}, {}
    for line in section[:-1]:
        match = re.fullmatch(r'  node ([1-6]): leads (.+)', line)
        if not match:
            raise ValueError('missing or malformed member reply')
        node = int(match[1])
        if node > members or node in reporters:
            raise ValueError('invalid or repeated reporter')
        reporters.append(node)
        if match[2] == 'none':
            continue
        for item in match[2].split(', '):
            claim = re.fullmatch(r'group ([02]) \(term ([1-9][0-9]{0,19})\)', item)
            if not claim:
                raise ValueError('malformed group or term')
            group, term = map(int, claim.groups())
            if term >= 1 << 64 or node not in VOTERS[group] or group in leaders:
                raise ValueError('invalid or conflicting leader claim')
            leaders[group] = node
            terms[group] = term
    if leaders.keys() != VOTERS.keys():
        raise ValueError('missing leader')
    distinct = len(set(leaders.values()))
    summary = (f'  leaders: 2/2 groups on {distinct} distinct node(s); '
               f'{members}/{members} members reported')
    if section[-1] != summary:
        raise ValueError('placement summary disagrees with reports')
    return dict(rc=rc, reporters=reporters, leaders=leaders, terms=terms)
