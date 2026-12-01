"""Each given-up case of the two unit harnesses, alone, over another write.c: one red or green line per case.
Usage, from the repository root: python3 scripts/evidence/k217/tail_red.py <write.c>"""
import os, re, subprocess, sys
from pathlib import Path

source = Path(sys.argv[1]).resolve()
CASES = {'earlier PUT fails': '/* Route 1:', 'whole image': '/* The same over a whole-chunk image',
         'patched whole image': '/* A whole image that was patched', 're-dirtied by a write()': '/* Route 2:',
         'nothing left': "/* Nothing of this client's", 'nothing to cut': '/* No cut:'}


def run(script, env):
    r = subprocess.run([sys.executable, str(script)] + (['fail'] if 'put' in script.name else []),
                       env=dict(os.environ, **env), capture_output=True, text=True)
    why = re.search(r'FAIL line .*|Assertion.*?failed: \([^\n]*', r.stdout + r.stderr)
    return 'PASS' if not r.returncode else 'RED ' + (why.group(0)[:150] if why else 'rc=%d' % r.returncode)


def variant(name, text):
    # The copy stays in tests/ so that it finds the helpers beside it; removed after its run.
    p = Path('tests') / name
    p.write_text(text)
    return p


text = Path('tests/test_put_window_callers.py').read_text()
loop = text.index('static void given_up_cases(void) {')
body = text.index('\n', text.index('for(int direct=0;direct<2;direct++) {', loop)) + 1
end = text.index('\n    }\n}\n', body)
starts = [text.rindex('\n', 0, text.index(mark, body)) + 1 for mark in CASES.values()]
assert starts == sorted(starts)
for k, case in enumerate(CASES):
    block = text[starts[k]:starts[k + 1] if k + 1 < len(starts) else end]
    for direct, path in enumerate(('pipeline', 'direct')):
        t = text[:body] + block + text[end:]
        t = t.replace('for(int direct=0;direct<2;direct++) {\n', 'for(int direct=%d;direct<=%d;direct++) {\n' % (direct, direct))
        # only the given-up cases run: the other assertions of the scenario are not what is asked here
        t = t.replace('    if(!strcmp(sc,"ok")) {', '    if(!strcmp(sc,"fail")){given_up_cases();return 0;}\n    if(!strcmp(sc,"ok")) {')
        p = variant('_tmp_tail_put.py', t)
        try:
            env = {'WRITER_TEST_SOURCE': str(source), 'WRITER_TEST_CFLAGS': '-Wno-unused-function'}  # one block alone
            print('put_window %-24s %-8s %s' % (case, path, run(p, env)), flush=True)
        finally:
            p.unlink()
text = Path('tests/test_k38_stale_span_replay.py').read_text()
for shape, case in enumerate(('two ranges', 'whole image', 'nothing left', 'patched whole image')):
    p = variant('_tmp_tail_k38.py', text.replace('for(int shape=0;shape<4;shape++){',
                                                 'for(int shape=%d;shape<=%d;shape++){' % (shape, shape)))
    try:
        print('replay     %-24s          %s' % (case, run(p, {'K38_WRITE_SOURCE': str(source)})), flush=True)
    finally:
        p.unlink()
