#!/usr/bin/env python3
"""Generate private G/H instrumentation in a NEW source archive; never builds/runs it."""
import argparse
import hashlib
import io
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[4]
HERE = Path(__file__).resolve().parent


def sha(data):
    return hashlib.sha256(data).hexdigest()


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError('source hook changed: ' + old[:100])
    return text.replace(old, new)


def instrument(text):
    if 'stage3_gh_capture.h' in text or 'gh_emit(' in text:
        raise ValueError('source is already instrumented')
    text = replace_once(text, '#include "write_prof.h"', '#include "write_prof.h"\n#include "stage3_gh_capture.h"')
    text = replace_once(text, 'static int write_prof_on(void)\n{',
                        'static int write_prof_on(void)\n{\n    return 1; /* private G/H measurement build */')
    text = replace_once(text, '    efs_wprof_add(&g_wprof[phase], us);',
                        '    gh_emit(2, (uint64_t)phase, us, 0, 0);\n    efs_wprof_add(&g_wprof[phase], us);')
    text = replace_once(text, '    uint64_t a0 = 0;\n    uint64_t wp0 = write_prof_on() ? wprof_now() : 0;',
                        '    gh_emit(1, g->group, index, term, clen && cmd ? cmd[0] : 0);\n    uint64_t a0 = 0;\n    uint64_t wp0 = write_prof_on() ? wprof_now() : 0;')
    signature = ('static int host_wait_verdict(struct efs_raft_host *h, uint8_t group,\n'
                 '                             uint64_t idx, uint64_t term, int *hint)\n{')
    text = replace_once(text, signature, signature.replace('host_wait_verdict(', 'gh_wait_verdict_impl('))
    marker = '/* Wait for (idx, term) to apply; only checks that OUR entry is the one that'
    wrapper = '''static int host_wait_verdict(struct efs_raft_host *h, uint8_t group,
                             uint64_t idx, uint64_t term, int *hint)
{
    gh_emit(3, group, idx, term, 0);
    int rc = gh_wait_verdict_impl(h, group, idx, term, hint);
    gh_emit(4, group, idx, term, (uint64_t)(int64_t)rc);
    return rc;
}

'''
    return replace_once(text, marker, wrapper + marker)


def prepare(out, prefix, session):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', session):
        raise ValueError('session must be a new opaque ASCII run identifier')
    # Prefix is compiled into C; avoid shell/C quoting ambiguity.
    if not re.fullmatch(r'/[a-zA-Z0-9_./-]+', prefix) or '..' in Path(prefix).parts:
        raise ValueError('absolute simple output prefix required')
    if out.exists():
        raise ValueError('output must not exist')
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    if subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=ROOT):
        raise ValueError('commit implementation before preparing: tracked source dirty')
    archive = subprocess.check_output(['git', 'archive', commit], cwd=ROOT)
    original = subprocess.check_output(['git', 'show', commit+':src/server/raft_host.c'], cwd=ROOT)
    modified = instrument(original.decode())
    header = (HERE/'capture.h').read_bytes()
    spec=importlib.util.spec_from_file_location('h_hooks', HERE/'h_hooks.py')
    hooks=importlib.util.module_from_spec(spec);spec.loader.exec_module(hooks)
    inputs={path:subprocess.check_output(['git','show',commit+':'+path],cwd=ROOT).decode() for path in hooks.PATHS}
    inputs['src/server/raft_host.c']=modified
    changed=hooks.instrument(inputs)
    support={name:(HERE/name).read_bytes() for name in ('correlate.h','correlate.c','h_hooks.py','correlate.py')}
    binding = sha(archive + header + (HERE/'prepare.py').read_bytes()+b''.join(support.values()))
    config = '#define GH_OUTPUT '+json.dumps(prefix)+'\n#define GH_SESSION '+json.dumps(session)+'\n#define GH_SOURCE '+json.dumps(binding)+'\n'
    out.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        # Archive is locally produced from this reviewed repository, no remote input.
        tar.extractall(out)
    for path,contents in changed.items(): (out/path).write_text(contents)
    (out/'src/common/stage3_h.h').write_bytes(support['correlate.h'])
    (out/'src/common/stage3_h.c').write_bytes(support['correlate.c'])
    (out/'src/common/stage3_h_config.h').write_text(config)
    make=(out/'Makefile').read_text()
    make=replace_once(make, '$(COMMON_DIR)/batch_obs.c \\\n', '$(COMMON_DIR)/batch_obs.c $(COMMON_DIR)/stage3_h.c \\\n')
    (out/'Makefile').write_text(make)
    changed['Makefile']=make
    (out/'src/server/stage3_gh_capture.h').write_bytes(config.encode()+header)
    manifest = dict(schema=1, source_commit=commit, source_binding=binding,
                    session=session, output_prefix=prefix, archive_sha256=sha(archive),
                    original_host_sha256=sha(original), instrumented_host_sha256=sha(changed['src/server/raft_host.c'].encode()),
                    header_sha256=sha(config.encode()+header),
                    generator_sha256=sha((HERE/'prepare.py').read_bytes()),
                    build='NOTRUN', live='NOTRUN', performance_comparable=False,
                    full_file_correlation='instrumented; live validation NOTRUN',
                    instrumented_sources={path:sha(contents.encode()) for path,contents in changed.items()},
                    h_config_sha256=sha(config.encode()),
                    h_support_sha256={name:sha(content) for name,content in support.items()})
    (out/'gh-manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    return manifest


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--output-prefix', required=True)
    p.add_argument('--session', required=True)
    a = p.parse_args()
    print(json.dumps(prepare(a.out, a.output_prefix, a.session), indent=2))
