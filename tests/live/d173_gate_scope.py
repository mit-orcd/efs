"""Restricted host recipes must default to NOTRUN, including indirect drivers."""
from pathlib import Path
import ast
import re
import shlex

source = (Path(__file__).resolve().parents[2] / 'scripts/evidence/d173-night/checks.py').read_text()
definitions = [node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name == 'excluded']
exec(compile(ast.Module(body=definitions, type_ignores=[]), 'checks.py', 'exec'))
assert excluded('python3 tests/test_k122_same_chunk.py')
assert excluded('python3 tests/test_k122_same_chunk.py multi2')
assert excluded('python3 tests/test_future_wrapper.py')
assert not excluded('python3 tests/test_live_protocol_version.py')
print('D173 scope PASS')
