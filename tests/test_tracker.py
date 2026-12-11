#!/usr/bin/env python3
"""tools/tracker: the API, the HTML forms and the five queries against a real server."""
import json
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from html import escape
from pathlib import Path
from urllib.parse import quote, urlencode

TRACKER = str(Path(__file__).resolve().parents[1] / 'tools/tracker/tracker.py')
NASTY = '<script>alert("x")</script> \'q\'\nline two'
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def call(method, path, body=None, form=None, headers=None):
    headers = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers.setdefault('Content-Type', 'application/json')
    if form is not None:
        data = urlencode(form).encode()
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with opener.open(req, timeout=10) as r:
            status, text, kind = r.status, r.read().decode(), r.headers.get_content_type()
    except urllib.error.HTTPError as e:
        status, text, kind = e.code, e.read().decode(), e.headers.get_content_type()
    return status, json.loads(text) if kind == 'application/json' else text


def ok(expected, method, path, **kw):
    status, result = call(method, path, **kw)
    assert status == expected, (method, path, status, result)
    return result


def post(table, **row):
    return ok(201, 'POST', '/api/' + table, body=row)


def run():
    meta = ok(200, 'GET', '/api')
    assert len(meta['tables']) == 9 and meta['tables']['mount']['key'] == ['host_name', 'mount_point']

    # insert, get, filter, patch, delete
    post('work_item', id='K339', title=NASTY, state='OPEN')
    post('work_item', id='K1', title='old', state='FIXED')
    assert ok(200, 'GET', '/api/work_item/K339')['title'] == NASTY
    assert [r['id'] for r in ok(200, 'GET', '/api/work_item?state=OPEN')] == ['K339']
    assert len(ok(200, 'GET', '/api/work_item?limit=1')) == 1
    assert ok(200, 'PATCH', '/api/work_item/K1', body={'state': 'VERIFIED'})['state'] == 'VERIFIED'
    ok(200, 'DELETE', '/api/work_item/K1')
    ok(404, 'GET', '/api/work_item/K1')

    # errors
    assert 'nope' in ok(404, 'GET', '/api/nope')['error']
    assert 'colour' in ok(400, 'GET', '/api/work_item?colour=red')['error']
    assert 'colour' in ok(400, 'PATCH', '/api/work_item/K339', body={'colour': 'red'})['error']
    err = ok(409, 'POST', '/api/session_work', body={'session_id': 'none', 'work_item_id': 'K339', 'role': 'fix'})
    assert 'FOREIGN KEY' in err['error']
    assert 'NOT NULL' in ok(409, 'POST', '/api/work_item', body={'id': 'K2'})['error']

    # other web sites are refused
    ok(403, 'GET', '/api', headers={'Host': 'evil.example'})
    ok(403, 'POST', '/ui/work_item', form={'id': 'K9'}, headers={'Origin': 'http://evil.example'})
    ok(400, 'POST', '/api/work_item', body={}, headers={'Content-Type': 'text/plain'})

    # fixture for the queries
    now = time.strftime('%Y-%m-%d %H:%M', time.gmtime())
    for h in ('amd', 'fcstor007', 'fstor007'):
        post('host', name=h, allowed_uses='clusters')
    post('host_login', alias='amd', host_name='amd', method='ssh')
    post('session', id='local_1', title='drill', agent='claude', state='running', started_at=now)
    post('session_work', session_id='local_1', work_item_id='K339', role='fix')
    post('cluster', name='four', owner='codex', standing=1, state='up')
    member = post('member', cluster_name='four', node_no=1, host_name='fcstor007', store_paths='/data1/01/s')
    post('mount', host_name='fstor007', mount_point='/data1/efs/mounts/a', member_id=member['id'])
    use = post('session_use', session_id='local_1', host_name='amd', purpose='build', started_at=now)

    assert ok(200, 'GET', '/api/q/work/K339')[0]['host_name'] == 'amd'
    assert [h['name'] for h in ok(200, 'GET', '/api/q/free-hosts')] == ['amd']
    assert ok(200, 'GET', '/api/q/login/amd')[0]['method'] == 'ssh'
    assert ok(200, 'GET', '/api/q/clusters')[0]['mount_host'] == 'fstor007'
    assert ok(200, 'GET', '/api/q/host-sessions/amd')[0]['session_id'] == 'local_1'

    # composite keys, with slashes in the last part (encoded or not), and a changed integer key
    for point in ('/data1/efs/mounts/a', quote('/data1/efs/mounts/a', safe='')):
        assert ok(200, 'GET', '/api/mount/fstor007/' + point)['member_id'] == member['id']
    assert ok(200, 'GET', '/api/session_work/local_1/K339/fix')['role'] == 'fix'
    assert ok(200, 'PATCH', '/api/session_use/%d' % use['id'], body={'id': 50})['id'] == 50
    ok(409, 'DELETE', '/api/host/amd')  # still referenced

    # HTML: every page renders, values are escaped, forms change data
    assert 'work_item</a>: 1 rows' in ok(200, 'GET', '/')
    for table in meta['tables']:
        ok(200, 'GET', '/ui/' + table)
    for path in ('/ui/work_item', '/ui/work_item/K339', '/ui/work_item/K339?delete=1'):
        html = ok(200, 'GET', path)
        assert '<script>' not in html and escape(NASTY) in html, path
    assert 'never a password, key or token' in ok(200, 'GET', '/ui/host_login')
    assert 'never a password, key or token' in ok(200, 'GET', '/ui/host_login/amd')
    # a form page carries the stylesheet and marks NOT NULL columns required
    html = ok(200, 'GET', '/ui/work_item/K339')
    assert '<style>' in html and 'prefers-color-scheme:dark' in html
    assert '<textarea id="f-title" name="title" required' in html and 'name="kind" required' not in html
    assert '<option value="local_1" selected>' in ok(200, 'GET', '/ui/session_work/local_1/K339/fix')
    ok(200, 'PATCH', '/api/work_item/K339', body={'state': 'ODD'})
    assert '<option value="ODD" selected>' in ok(200, 'GET', '/ui/work_item/K339')
    assert 'Nothing here yet' not in ok(200, 'GET', '/ui/host')
    # a database error is shown beside the form, which keeps what was typed
    html = ok(409, 'POST', '/ui/work_item', form={'id': 'K339', 'title': 'typed', 'state': 'OPEN'})
    assert 'Not saved: UNIQUE' in html and '>\ntyped</textarea>' in html
    assert 'Not saved: NOT NULL' in ok(409, 'POST', '/ui/work_item/K339', form={'title': '', 'state': 'OPEN'})
    assert 'Not deleted: FOREIGN KEY' in ok(409, 'POST', '/ui/host/amd?delete=1', form={})

    assert 'leave empty to number it' not in ok(200, 'GET', '/ui/member/%d' % member['id'])
    cleared = dict(member, id='')
    assert 'Not saved' in ok(409, 'POST', '/ui/member/%d' % member['id'], form=cleared)

    # the redirect after each POST is followed, so these end in 200
    html = ok(200, 'POST', '/ui/work_item', form={'id': 'K5', 'title': 'a\r\nb', 'state': 'OPEN', 'kind': ''})
    assert 'Row added.' in html
    assert ok(200, 'GET', '/api/work_item/K5')['title'] == 'a\nb'
    ok(200, 'POST', '/ui/work_item/K5', form={'id': 'K5', 'title': NASTY, 'state': 'FIXED', 'kind': ''})
    row = ok(200, 'GET', '/api/work_item/K5')
    assert row['title'] == NASTY and row['kind'] is None
    ok(200, 'GET', '/ui/work_item/K5?delete=1')
    ok(200, 'GET', '/api/work_item/K5')  # asking is not deleting
    ok(200, 'POST', '/ui/work_item/K5?delete=1', form={})
    ok(404, 'GET', '/api/work_item/K5')
    point = quote('/data1/efs/mounts/a', safe='')
    assert '/ui/mount/fstor007/' + point in ok(200, 'GET', '/ui/mount')
    ok(200, 'GET', '/ui/mount/fstor007/' + point)


with tempfile.TemporaryDirectory() as tmp:
    refused = subprocess.run([sys.executable, TRACKER, '--db', tmp + '/x.db', '--port', '17001'],
                             capture_output=True, text=True, timeout=10)
    assert refused.returncode != 0 and '17000' in refused.stderr
    server = subprocess.Popen([sys.executable, TRACKER, '--db', tmp + '/t.db', '--port', '0'],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        base = server.stdout.readline().split()[1].rstrip('/')
        run()
    finally:
        server.terminate()
        server.wait(timeout=10)
print('PASS test_tracker')
