#!/usr/bin/env python3
"""Validate real graph traces; missing/reversed edges must not pass by curation."""
import copy
from collections import defaultdict
import importlib.util
import json
import os
import shutil
import sys
import subprocess
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import measure_question_routes as mq
spec = importlib.util.spec_from_file_location("efs_graph", ROOT / "scripts/build-code-graph.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class DocumentSections(unittest.TestCase):
    def test_fences_crlf_and_final_heading_locations(self):
        # Heading-like examples do not become sections; mixed fence markers
        # cannot close one another. The final heading has no trailing newline.
        text = ("preamble\r\n# First ###\r\n```python\r\n## hidden\r\n"
                "~~~\r\n### still hidden\r\n```\r\n## Second\r\n"
                "  ~~~text\r\n# hidden too\r\n  ~~~\r\n###### Final")
        self.assertEqual(m.document_sections(text.splitlines()),
                         [(2, "First", 1), (8, "Second", 2), (12, "Final", 6)])

    def test_empty_unheaded_and_unclosed_fence(self):
        for text in ("", "\r\n", "preamble\nplain text", "```\n# hidden"):
            with self.subTest(text=text):
                self.assertEqual(m.document_sections(text.splitlines()), [])
        self.assertEqual(m.document_sections(["# Only"]), [(1, "Only", 1)])


class GraphChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = json.loads((ROOT / "graphify-out/graph.json").read_text())
        cls.cases = json.loads((ROOT / "tools/graphify/known-bugs.json").read_text())["cases"]

    def test_real_known_paths(self):
        self.assertEqual(len(m.validate(self.graph, ROOT, self.cases)), len(self.cases))

    def test_missing_production_call_refused(self):
        g = copy.deepcopy(self.graph)
        nodes = {n['id']: n for n in g['nodes']}
        source = m.resolve_symbol(nodes, self.cases[0]['production'])
        target = m.resolve_symbol(nodes, self.cases[0]['calls'][0])
        g['links'] = [e for e in g['links'] if not (e['source'] == source and e['target'] == target and e['relation'] == 'calls')]
        with self.assertRaisesRegex(ValueError, 'missing AST call'):
            m.validate(g, ROOT, self.cases)

    def test_reversed_call_refused(self):
        g = copy.deepcopy(self.graph)
        nodes = {n['id']: n for n in g['nodes']}
        source = m.resolve_symbol(nodes, self.cases[1]['production'])
        target = m.resolve_symbol(nodes, self.cases[1]['calls'][0])
        for e in g['links']:
            if e['source'] == source and e['target'] == target and e['relation'] == 'calls':
                e['source'], e['target'] = e['target'], e['source']
        with self.assertRaisesRegex(ValueError, 'missing AST call'):
            m.validate(g, ROOT, self.cases)

    def test_curated_call_cannot_replace_ast(self):
        g = copy.deepcopy(self.graph)
        nodes = {n['id']: n for n in g['nodes']}
        source = m.resolve_symbol(nodes, self.cases[0]['production'])
        target = m.resolve_symbol(nodes, self.cases[0]['calls'][0])
        for e in g['links']:
            if e['source'] == source and e['target'] == target and e['relation'] == 'calls':
                e['evidence_method'] = 'reviewed-known-bug-manifest'
        with self.assertRaisesRegex(ValueError, 'missing AST call'):
            m.validate(g, ROOT, self.cases)

    def test_missing_oracle_refused(self):
        g = copy.deepcopy(self.graph)
        g['links'] = [e for e in g['links'] if e['relation'] != 'regression_for']
        with self.assertRaisesRegex(ValueError, 'missing issue/oracle trace'):
            m.validate(g, ROOT, self.cases)

    def test_changed_oracle_contract_refused(self):
        cases = copy.deepcopy(self.cases)
        cases[0]['oracle_literals'].append('THIS_ASSERTION_DOES_NOT_EXIST')
        with self.assertRaisesRegex(ValueError, 'oracle changed'):
            m.validate(self.graph, ROOT, cases)

    def test_dangling_endpoint_refused(self):
        g = copy.deepcopy(self.graph)
        g['links'].append(dict(source='MISSING', target=g['nodes'][0]['id'], relation='calls', confidence='EXTRACTED'))
        with self.assertRaisesRegex(ValueError, 'dangling endpoint'):
            m.validate(g, ROOT, self.cases)

    def test_hook_installer_preserves_original_and_other_branches(self):
        with tempfile.TemporaryDirectory(prefix="efs-graph-hooks-") as temp:
            root = Path(temp)
            (root / "scripts").mkdir()
            (root / "tools/graphify").mkdir(parents=True)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            installer = root / "scripts/install-code-graph-hooks.py"
            shutil.copyfile(ROOT / "scripts/install-code-graph-hooks.py", installer)
            calls = root / "calls"
            (root / "scripts/rebuild-code-graph.sh").write_text('echo build >> calls\n')
            scope = root / "tools/graphify/scope.json"
            scope.write_text('{}')
            hook = root / ".git/hooks/post-commit"
            original = '#!/bin/sh\nprintf "%s\\n" "${GRAPHIFY_SKIP_HOOK:-unset}" >> calls\n'
            hook.write_text(original)
            hook.chmod(0o755)
            env = dict(os.environ)
            env.pop("GRAPHIFY_SKIP_HOOK", None)
            # Git variables inherited from a caller's hook must not select it.
            for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
                env.pop(key, None)
            subprocess.run(["python3", str(installer)], cwd=root, env=env, check=True, stdout=subprocess.DEVNULL)
            wrapper = hook.read_bytes()
            subprocess.run([str(hook)], cwd=root, env=env, check=True)
            self.assertEqual(calls.read_text().splitlines(), ["1", "build"])
            scope.unlink()
            subprocess.run([str(hook)], cwd=root, env=env, check=True)
            self.assertEqual(calls.read_text().splitlines(), ["1", "build", "unset"])
            scope.write_text('{}')
            subprocess.run([str(hook)], cwd=root, env=dict(env, GRAPHIFY_SKIP_HOOK="1"), check=True)
            self.assertEqual(calls.read_text().splitlines(), ["1", "build", "unset", "1"])
            subprocess.run(["python3", str(installer)], cwd=root, env=env, check=True, stdout=subprocess.DEVNULL)
            self.assertEqual(hook.read_bytes(), wrapper)
            self.assertEqual((root / ".git/hooks/post-commit.before-efs-code-graph").read_text(), original)

    def test_component_nodes_name_guide_contract_implementation_tests(self):
        # Task EB: one node per component; its edges are the compact starting set.
        nodes = {n['id']: n for n in self.graph['nodes']}
        def targets(tag, relation):
            cid = 'efs:component:' + tag
            self.assertIn(cid, nodes)
            self.assertEqual(nodes[cid]['label'], tag)
            return sorted(e['target'] for e in self.graph['links'] if e['source'] == cid and e['relation'] == relation)
        self.assertEqual(targets('client/efs_fuse.writeback', 'guided_by'), ['efs:file:src/client/efs_fuse/README.md'])
        self.assertEqual(targets('client/efs_fuse.writeback', 'contract'), ['efs:file:src/client/efs_fuse/writeback.h'])
        self.assertEqual(targets('client/efs_fuse.writeback', 'implemented_by'), ['efs:file:src/client/efs_fuse/writeback.c'])
        self.assertIn('efs:file:tests/test_wb_interface.c', targets('client/efs_fuse.writeback', 'tested_by'))
        # a second catalogue tag routes a test to its other component too
        self.assertIn('efs:file:tests/test_open_lease.py', targets('client/efs_fuse.open', 'tested_by'))
        self.assertIn('efs:file:tests/test_open_interface.c', targets('client/efs_fuse.open', 'tested_by'))
        self.assertEqual(targets('client/efs_fuse.find_res', 'contract'), ['efs:file:src/client/efs_fuse/find_res.h'])
        self.assertIn('efs:file:tests/test_find_res_interface.c', targets('client/efs_fuse.find_res', 'tested_by'))
        # a tag-only component (no file of its own) still has its guide and tests
        self.assertEqual(targets('server/raft_host.read_index', 'guided_by'), ['efs:file:src/server/README.md'])
        self.assertTrue(targets('server/raft_host.read_index', 'tested_by'))
        self.assertEqual(targets('server/raft_host.read_index', 'implemented_by'), [])
        # a declared function prefix with no rows still has its node (Task ED)
        self.assertEqual(targets('server/raft_host.publish', 'guided_by'), ['efs:file:src/server/README.md'])
        self.assertEqual(targets('server/raft_host.publish', 'tested_by'), [])
        # Task EF: every component's tested_by set is what tests_for.py answers
        tf = m.tests_for_module(ROOT)
        rows = list(tf.catalogue())
        code = {n['source_file'] for n in self.graph['nodes'] if n['id'] == 'efs:file:' + n.get('source_file', '')}
        config = json.loads((ROOT / 'tools/graphify/scope.json').read_text())
        tested = defaultdict(list)
        for e in self.graph['links']:
            if e['relation'] == 'tested_by' and e['source'].startswith('efs:component:'):
                tested[e['source']].append(e)
        def expected(tag):
            try:
                selected, answered = tf.resolve(rows, tag)
            except LookupError:
                return set(), None
            return {'efs:file:' + t for cmd, _ in selected for t in m.test_files(cmd, code, config)}, answered
        components = [n['label'] for n in self.graph['nodes'] if n['id'].startswith('efs:component:')]
        self.assertGreater(len(components), 100)
        for tag in components:
            want, answered = expected(tag)
            got = tested['efs:component:' + tag]
            self.assertEqual({e['target'] for e in got}, want, tag)
            self.assertEqual(len(got), len(want), tag)  # one edge per file
            label = {('EXTRACTED', 'test-catalogue')} if answered == tag else {('INFERRED', 'inherited:%s' % answered)}
            self.assertTrue(not got or {(e['confidence'], e['evidence_method']) for e in got} == label, tag)
        publish = tested['efs:component:meta/meta_apply.publish']
        self.assertEqual({e['target'] for e in publish}, expected('meta/meta_apply')[0])
        self.assertEqual({e['confidence'] for e in publish}, {'INFERRED'})
        raft_files = {'efs:file:' + t for cmd, _ in tf.select(rows, 'server/raft_host') for t in m.test_files(cmd, code, config)}
        self.assertEqual(len(tested['efs:component:server/raft_host']), len(raft_files))
        # the guides are documents: sections and literal symbol mentions
        self.assertTrue(any(n.get('source_file') == 'src/client/efs_fuse/README.md' and n.get('kind') == 'document_section'
                            for n in self.graph['nodes']))
        self.assertEqual(m.component_tag('src/client/efs_fuse/open.c'), 'client/efs_fuse.open')
        self.assertEqual(m.component_tag('src/client/write.c'), 'client/write')
        self.assertEqual(m.component_tag('src/meta/meta_apply/publish.c'), 'meta/meta_apply.publish')

    # Task V7: one paraphrase per route, kept here and not in routes.json, so the
    # behaviour test does not pass by string identity alone.
    PARAPHRASES = {
        "which session holds a file's cache rights": "who has to be fenced when one client never gives a file's caching back",
        "leader admission proposal windows": "where are real leader ticket queue cohorts observed before proposal",
        "Stage 3 round phases committed entries measurement": "how do diagnostic fixtures separate proposal calls from actual committed entries",
        "mtime_monotonic_many_writes timeout": "eighty serial append context closes exceed fifteen seconds",
        "concurrent_creates_same_dir timeout": "eight threads creating one-byte files in one directory exceed fifteen seconds",
        "names_crazy_dirs timeout": "which filename directory operation exceeded the case deadline",
        "PUT attribution lifecycle rejects provenance": "why does the PUT diagnostic round reject its running ELF identity",
        "PUT phase snapshot is incomplete": "why did bounded PUT timing lose a producer row",
        "ticket STATUS repeats ReadIndex for the same group": "does a PUT ticket status need two same-group quorum reads",
        "first PUT repeats FileID lookup after open": "why does PUT fetch a generation already confirmed by OPEN",
        "dir_many_files timeout": "creating many files times out during regular CREATE",
        "after a fragment PUT lands who owns retrying its REPORT until metadata publication acknowledges it": "who retains a landed upload when its metadata report fails",
        "can shutdown free a read request": "does stopping the host wait for an outstanding read proof",
        "For a metadata command that stages changes and then aborts, what can other threads observe before and after the abort?": "can another reader see metadata changes from an aborted apply",
        "what wakes a read waiter after a leadership change": "which sleeping read gets woken when the leader changes",
        "which code publishes a role or term change to handlers": "where is a new term or role announced to request handlers",
        "handler keeps using a stale leader view": "request handler still sees the old leader after a role change",
        "read request sleeps waiting for a quorum proof": "read stuck until the quorum confirms leadership",
        "can a flush wait for a PUT that is still in flight": "does fsync block on a chunk upload that has not finished",
        "what closes a PUT window when the PUT fails": "who ends the open PUT window after an upload error",
        "reader blocked while a chunk PUT is in progress": "read hangs while a chunk is being uploaded",
        "another user sees my find results": "search results of one user leak to a different user",
        "find query file reads old bytes after the search changed": "reading a find result returns outdated content",
        "fsync reports an old write error twice": "the same background write failure is reported on two syncs",
        "write call hangs when many writes are queued": "write blocks when the write-back queue is full",
        "file closed but its lease is never released": "after close the file lease stays held",
        "open of a file answers busy": "opening a file returns EBUSY",
        "fsync EIO after an O_APPEND write then a pwrite past the end": "appending then writing beyond the file end makes fsync return an I/O error",
    }

    def routes(self):
        return json.loads((ROOT / 'tools/graphify/routes.json').read_text())['routes']

    def test_routes_name_components_at_most_four_each(self):
        ids = {n['id'] for n in self.graph['nodes']}
        per = defaultdict(int)
        for r in self.routes():
            self.assertIn('efs:component:' + r['component'], ids, r)
            self.assertTrue(r['question'].strip() and r['why'].strip(), r)
            per[r['component']] += 1
        self.assertTrue(all(n <= 4 for n in per.values()), dict(per))
        answered = [e for e in self.graph['links'] if e['relation'] == 'answered_by']
        self.assertEqual(len(answered), len(self.routes()))

    def test_query_of_a_route_question_names_its_owner_early(self):
        for r in self.routes():
            pos = mq.measure(ROOT, r['question'], r['component'])['position']
            self.assertEqual(pos, 1, (r['question'], pos))  # the recorded wording leads with its route

    def test_query_of_a_paraphrase_names_the_owner_early(self):
        # Report only. A paraphrase reaches the owner when graphify's own word
        # scoring happens to seed the route node; that depends on unrelated
        # labels in the graph, so a count is not a guarantee to assert.
        hits = 0
        for r in self.routes():
            pos = mq.measure(ROOT, self.PARAPHRASES[r['question']], r['component'])['position']
            hits += bool(pos and pos <= 10)
        print('paraphrases reaching the owner within 10 nodes: %d of %d (reported, not asserted)'
              % (hits, len(self.routes())), flush=True)

    def test_scope_retains_models_excludes_history(self):
        # select_files lists tracked files; the gate runs from a git archive.
        if subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=ROOT,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
            print("NOTRUN: code-graph scope selection needs a git checkout (git ls-files)", flush=True)
            self.skipTest("no git checkout")
        config = json.loads((ROOT / 'tools/graphify/scope.json').read_text())
        code, docs = m.select_files(ROOT, config)
        self.assertIn('tests/d39_model.py', code)
        self.assertIn('scripts/evidence/w127/w127_incompatible_entry.sh', code)
        self.assertIn('tests/live/raft_read_freshness.py', code)
        self.assertIn('docs/status/decisions.md', docs)
        self.assertIn('src/client/efs_fuse/README.md', docs)
        self.assertNotIn('src/client/efs_fuse/README.md', code)
        self.assertNotIn('docs/how-it-works/architecture-full.md', docs)
        self.assertFalse(any(p.startswith(('results/', 'deps/', 'docs/archive/')) for p in code + docs))


if __name__ == '__main__':
    unittest.main()
