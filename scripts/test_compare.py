#!/usr/bin/env python3
"""Compare the tests that did not pass in two `make -i test` / `test-long` logs.

  test_compare.py BASE.log HEAD.log [--host NAME]        # logs
  test_compare.py --run 'ssh a ...' 'ssh b ...'          # or a command per arm

A log is either a `make -i test` / `test-long` log or the summary.txt of
scripts/make_test_summary.sh (the gate runner). The summary names only the
commands that failed or were NOTRUN: there is no FAIL or NORESULT check on a
passing command, and MISSING is only "HEAD's TOTAL is smaller than BASE's".

Make logs must hold stdout and stderr together (`make -i test > log 2>&1`); `make -i`
exits 0 whatever happens, so neither its status nor a FAIL grep is a verdict.
Kinds: EXIT, ABORT, SIGNAL, TIMEOUT (make and shell lines), FAIL (a FAIL line
that is not an expected one), NORESULT (a test printed no verdict), NOTRUN, and
MISSING (started in BASE, not in HEAD: a cut or aborted log).
--host selects the rows of tests/known_env_failures.tsv; they are printed as
KNOWN, never dropped. Exit 0: HEAD adds nothing unknown and both arms ran the
same number of tests; 1: it adds something, or the counts differ by more than
the known tests present in one arm only (a branch that adds a test says so here); 2: an arm
shows no test or is a cut summary (nothing to compare).
"""
import argparse, fnmatch, re, subprocess, sys, tempfile
from pathlib import Path

TEST = re.compile(r'^(?:[A-Za-z_]\w*=\S* )*(?:timeout \S+ )?(?:(?:python3|bash|sh) (?:-\w+ )*(?:tests|scripts)/|\./tests/|(?:set -e; )?\w+=\$\(mktemp)')
COMPILE = re.compile(r'^(?:gcc|cc|clang) .* -o (\S+)')
MAKE = re.compile(r'^make(?:\[\d+\])?: (?:\*\*\* )?(?:\[[^\]]*\] )?(.*?)(?: \(ignored\))?$')
MAKE_BAD = re.compile(r'^make(?:\[\d+\])?: (?:\*\*\* (?!Waiting)|\[[^\]]*\] )')
SIGNALS = r'Segmentation fault|Killed|Terminated|Bus error|Illegal instruction|Floating point exception|Trace/breakpoint trap'
SHELL = re.compile(rf'^(?:\S+: line \d+: +\d+ +)?(Aborted|{SIGNALS})(?: +\(core dumped\))?(?: {{2,}}.*)?$')
TIMEOUT = re.compile(r'\bTIMEOUT\b|\bTimeoutExpired\b')
FAIL = re.compile(r'\bFAIL(?:ED)?\b')
# Lines a passing test prints about a failure it wanted, and product log lines
# (a failure that matters also makes the test exit non-zero).
EXPECTED = re.compile(r'mutant\b.*\bkilled\b|FAIL(?:ED)? as (?:expected|required)|\bexpected_rc=(\d+) actual_rc=\1\b|^efs: ')
VERDICT = re.compile(r'\b(pass\w*|ok|fail\w*|notrun|skip\w*|finished|success\w*|fixed|clean|killed)\b|as expected|as required|0 failure', re.I)


def signal_kind(text):
    if re.search(r'Aborted|SIGABRT', text):
        return 'ABORT'
    if re.search(SIGNALS, text):
        return 'SIGNAL'
    return None


def parse_summary(lines):
    """summary.txt: `TOTAL n FAIL f NOTRUN k ...`, then one row per failure and NOTRUN."""
    head = re.match(r'TOTAL (\d+) FAIL (\d+) NOTRUN (\d+) ', lines[0])
    total, fails, notruns = map(int, head.groups())
    rows = [l.split('\t', 3) for l in lines if re.match(r'\d+\t-?\d+\t', l)]
    skips = [l.split('\t') for l in lines if l.startswith('NOTRUN\t')]
    if total and (len(rows), len(skips)) != (fails, notruns):
        raise ValueError(f'summary.txt says FAIL {fails} NOTRUN {notruns} but lists {len(rows)} and {len(skips)}: cut file')
    bad = {}
    for _, rc, name, rest in rows:
        rc = int(rc)
        kind = ('TIMEOUT' if rc == 124 else 'ABORT' if rc in (-6, 134)
                else 'SIGNAL' if rc < 0 or 128 < rc < 160 else 'EXIT')
        bad.setdefault((name.rstrip(' \\'), kind), rest.strip()[:200])
    for f in skips:
        bad.setdefault((f[2].rstrip(' \\'), 'NOTRUN'), f[3][:200])
    return [f'(command {i} of TOTAL)' for i in range(1, total + 1)], bad


def parse(text):
    """(tests started, {(test, kind): first line that shows it})."""
    if text.startswith('TOTAL '):
        return parse_summary(text.splitlines())
    started, bad = [], {}
    name, output, is_test, continued = '(before the first command)', [], False, False

    def add(kind, line):
        bad.setdefault((name, kind), line.strip()[:200])

    def close():
        if is_test and not any(n == name for n, _ in bad) and not any(VERDICT.search(x) for x in output):
            add('NORESULT', output[-1] if output else '(no output)')

    for line in text.splitlines():
        if continued:  # the rest of a recipe line ending in a backslash
            continued = line.endswith('\\')
            continue
        compile_ = COMPILE.match(line)
        if compile_ or TEST.match(line):
            close()
            is_test = not compile_
            # 150: the width make_test_summary.sh keeps, so both formats name a test alike
            name = f'compile {Path(compile_[1]).name}' if compile_ else line[:150].rstrip(' \\')
            output, continued = [], line.endswith('\\')
            if is_test:
                started.append(name)
            continue
        if MAKE_BAD.match(line):
            what = MAKE.match(line)[1]
            add('TIMEOUT' if what == 'Error 124' else signal_kind(what) or 'EXIT', line)
            continue
        output.append(line)
        shell = SHELL.match(line)
        if shell:
            add(signal_kind(shell[1]), line)
        if TIMEOUT.search(line) and not EXPECTED.search(line):
            add('TIMEOUT', line)
        if FAIL.search(line) and not EXPECTED.search(line):
            add('FAIL', line)
        if line.startswith('NOTRUN'):
            add('NOTRUN', line)
    close()
    return started, bad


def known_rows(path, host):
    rows = []
    for line in Path(path).read_text().splitlines():
        if line and not line.startswith('#'):
            pattern, test, reason = line.split('\t')
            if host and fnmatch.fnmatch(host, pattern):
                rows.append((test, reason))
    return rows


def known(rows, name):
    return next((why for test, why in rows if re.search(rf'(?<!\w){re.escape(test)}(?!\w)', name)), None)


def capture(command):
    with tempfile.NamedTemporaryFile('w+', delete=False, prefix='test-compare-', suffix='.log') as f:
        rc = subprocess.run(command, shell=True, stdout=f, stderr=subprocess.STDOUT).returncode
    print(f'# `{command}` exited {rc}, log {f.name}')
    return f.name


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('base')
    p.add_argument('head')
    p.add_argument('--run', action='store_true', help='BASE and HEAD are commands whose output is the log')
    p.add_argument('--host', help='host name, to mark its known failures')
    p.add_argument('--known', default=str(Path(__file__).resolve().parents[1] / 'tests/known_env_failures.tsv'))
    a = p.parse_args(argv)
    rows, arms = known_rows(a.known, a.host), []
    for label, arg in (('base', a.base), ('head', a.head)):
        path = capture(arg) if a.run else arg
        text = Path(path).read_text(errors='replace')
        try:
            started, bad = parse(text)
        except ValueError as e:
            print(f'== {label} {path}: {e}')
            return 2
        if not started:
            print(f'== {label} {path}: 0 test commands: not a make -i test log or a summary.txt with tests)')
            return 2
        arms.append((set(started), bad, text.startswith('TOTAL '), len(started)))
        print(f'== {label}: {len(started)} test commands, {len(bad)} did not pass')
        for (name, kind), line in sorted(bad.items()):
            why = known(rows, name)
            print(f'  {kind:8} {name}\n           {f"KNOWN: {why}" if why else line}')
    (base_ran, base, base_summary, base_count), (head_ran, head, head_summary, head_count) = arms
    missing = base_ran - head_ran
    if base_summary != head_summary:
        missing = set()
        print('== one arm is a summary.txt, the other a make log: MISSING not checked, kinds may differ')
    new = sorted(set(head) - set(base)) + sorted((n, 'MISSING') for n in missing)
    gone = sorted(set(base) - set(head))
    unknown = [k for k in new if not known(rows, k[0])]
    print(f'== difference: {len(new)} only in head ({len(unknown)} unknown), {len(gone)} only in base')
    for sign, keys in (('+', new), ('-', gone)):
        for name, kind in keys:
            print(f'  {sign} {kind:8} {name}{"  (KNOWN)" if known(rows, name) else ""}')
    # only a make log names its passing tests, so only there can a known row explain the gap
    extra = head_ran - base_ran if head_count > base_count else base_ran - head_ran
    gap = abs(head_count - base_count)
    explained = 0 if base_summary or head_summary else sum(1 for n in extra if known(rows, n))
    print(f'== test count: base {base_count}, head {head_count}, differ by {gap}, {explained} explained by known failures')
    if not (base_summary or head_summary):
        for name in sorted(head_ran - base_ran):
            print(f'  + ADDED    {name}')
    return 1 if unknown or gap > explained else 0


if __name__ == '__main__':
    sys.exit(main())
