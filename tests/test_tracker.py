#!/usr/bin/env python3
"""tools/tracker: the API, the HTML forms and the five queries against a real server."""
import json
import subprocess
import sys
import tempfile
import threading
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


def host(name, **values):
    row = dict(name=name, can_build=1, can_cluster=1, long_runs=1)
    row.update(values)
    return post('host', **row)


def cluster(name, kind, *hosts, **values):
    row = dict(name=name, kind=kind, nodes=len(hosts), state='off')
    row.update(values)
    post('cluster', **row)
    for number, h in enumerate(hosts, 1):
        post('member', cluster_name=name, node_no=number, host_name=h)


def checkout(expected, **body):
    return ok(expected, 'POST', '/api/checkout', body=body)


def release(expected, **body):
    return ok(expected, 'POST', '/api/release', body=body)


def test_checkout(now):
    for h in ('h1', 'h2', 'h3', 'h4'):
        host(h)
    host('h5', can_cluster=0)
    host('h6', rdma_device='rxe0')
    post('host_login', alias='h1_x', host_name='h1', method='ssh', user_name='someone')
    post('rule', id='P17K', text='No ports 17000 to 17999.')
    post('host_rule', host_name='h1', rule_id='P17K')
    for s in ('a', 'b'):
        post('session', id=s, title=s, agent='claude', state='running', started_at=now)
    cluster('mini', 'big', 'h3', 'h4', 'h4')  # three members, two hosts
    cluster('micro1', 'small', 'h1')
    cluster('micro2', 'small', 'h2')
    cluster('micro3', 'small', 'h3')  # shares h3 with mini
    cluster('micro0', 'small', 'h5')  # its host may not run a cluster
    cluster('micro4', 'soft', 'h6')
    post('cluster_rule', cluster_name='micro1', rule_id='P17K')
    post('cluster_conflict', a='micro1', b='mini')
    post('cluster_conflict', a='micro2', b='mini')
    ok(409, 'POST', '/api/cluster_conflict', body={'a': 'mini', 'b': 'micro3'})  # a must sort before b

    # bad requests
    assert 'unknown session' in checkout(400, session_id='zz', purpose='t', kind='small')['error']
    checkout(400, session_id='a', kind='small')
    checkout(400, session_id='a', purpose='t')
    checkout(400, session_id='a', purpose='t', kind='small', host='h1')
    checkout(404, session_id='a', purpose='t', cluster='nope')

    # by kind: the first free one in name order, then the next; the reply is enough to start
    got = checkout(200, session_id='a', purpose='t', kind='small')
    assert got['cluster']['name'] == 'micro1' and [h['name'] for h in got['hosts']] == ['h1']
    first = got['hosts'][0]
    assert first['logins'][0]['alias'] == 'h1_x' and first['logins'][0]['user_name'] == 'someone'
    assert first['rules'] == [{'id': 'P17K', 'text': 'No ports 17000 to 17999.'}]
    assert got['cluster']['rules'][0]['id'] == 'P17K' and got['cluster']['members'][0]['host_name'] == 'h1'
    assert first['can_cluster'] == 1 and 'store_root' in first
    assert checkout(200, session_id='b', purpose='t', kind='small')['cluster']['name'] == 'micro2'
    assert checkout(200, session_id='b', purpose='t', kind='small')['cluster']['name'] == 'micro3'
    refused = checkout(409, session_id='b', purpose='t', kind='small')
    assert {h['cluster'] for h in refused['held']} == {'micro1', 'micro2', 'micro3'}
    assert 'micro1 is held by a since' in refused['error'] and 'h5 has can_cluster=0' in refused['error']

    # shared host: mini includes h3, which micro3 holds
    assert 'micro3 is held by b' in checkout(409, session_id='a', purpose='t', cluster='mini')['error']
    checkout(409, session_id='a', purpose='t', host='h3')
    assert [c['name'] for c in ok(200, 'GET', '/api/free?kind=small')['clusters']] == []
    release(409, session_id='a', cluster='micro3')  # not a's
    release(200, session_id='a')
    release(409, session_id='a')
    assert len(release(200, session_id='b')['released']) == 2
    release(409, session_id='b', cluster='micro2')

    # conflict table: holding mini blocks micro1 and micro2 (no shared host), micro3 by host
    got = checkout(200, session_id='a', purpose='t', cluster='mini')
    assert [h['name'] for h in got['hosts']] == ['h3', 'h4']
    assert len(ok(200, 'GET', '/api/held')) == 2  # one hold per host, not per member
    assert 'mini is held by a' in checkout(409, session_id='b', purpose='t', kind='small')['error']
    assert 'release the cluster' in release(409, session_id='a', host='h4')['error']
    release(200, session_id='a', cluster='mini')
    assert checkout(200, session_id='b', purpose='t', kind='small')['cluster']['name'] == 'micro1'
    # and the other way round: holding micro1 blocks mini
    assert 'micro1 is held by b' in checkout(409, session_id='a', purpose='t', cluster='mini')['error']
    release(200, session_id='b')

    # rdma, nodes, down, host
    assert checkout(200, session_id='a', purpose='t', rdma=1)['cluster']['name'] == 'micro4'
    release(200, session_id='a')
    assert checkout(200, session_id='a', purpose='t', nodes=3)['cluster']['name'] == 'mini'
    release(200, session_id='a')
    ok(200, 'PATCH', '/api/cluster/micro4', body={'state': 'down'})
    assert 'it is down' in checkout(409, session_id='a', purpose='t', kind='soft')['error']
    checkout(200, session_id='a', purpose='t', cluster='micro4')  # by name, to repair it
    release(200, session_id='a')
    assert checkout(200, session_id='a', purpose='t', host='h5')['cluster'] is None
    assert 'h5' not in ok(200, 'GET', '/api/free')['hosts']
    release(200, session_id='a', host='h5')
    assert 'h5' in ok(200, 'GET', '/api/free')['hosts']

    # several agents at the same instant: exactly one gets it
    for round_no in range(15):
        barrier = threading.Barrier(6)
        results = []

        def grab():
            barrier.wait()
            results.append(call('POST', '/api/checkout',
                                body={'session_id': 'a', 'purpose': 'race', 'cluster': 'micro2'})[0])

        threads = [threading.Thread(target=grab) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert sorted(results) == [200] + [409] * 5, (round_no, results)
        release(200, session_id='a')

    # the In use page
    done = ok(200, 'POST', '/ui/inuse', form={'action': 'checkout', 'what': 'kind:small', 'session_id': 'a',
                                              'purpose': NASTY})
    assert 'Checked out.' in done and '<script>' not in done and 'micro1' in done
    assert 'micro1 is held by a' in ok(409, 'POST', '/ui/inuse', form={
        'action': 'checkout', 'what': 'cluster:micro1', 'session_id': 'b', 'purpose': 'x'})
    html = ok(200, 'POST', '/ui/inuse', form={'action': 'release', 'session_id': 'a', 'cluster': 'micro1'})
    assert 'Released.' in html and 'Nothing is checked out' in html
    ok(403, 'POST', '/ui/inuse', form={'action': 'release'}, headers={'Origin': 'http://evil.example'})


def run():
    meta = ok(200, 'GET', '/api')
    assert len(meta['tables']) == 13 and meta['tables']['mount']['key'] == ['host_name', 'mount_point']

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
        host(h)
    post('host_login', alias='amd', host_name='amd', method='ssh')
    post('session', id='local_1', title='drill', agent='claude', state='running', started_at=now)
    post('session_work', session_id='local_1', work_item_id='K339', role='fix')
    post('cluster', name='four', kind='orcd-medium', nodes=1, state='up')
    member = post('member', cluster_name='four', node_no=1, host_name='fcstor007', store_paths='/data1/01/s')
    post('mount', host_name='fstor007', mount_point='/data1/efs/mounts/a', member_id=member['id'])
    use = post('session_use', session_id='local_1', host_name='amd', purpose='build', started_at=now)

    assert ok(200, 'GET', '/api/q/work/K339')[0]['host_name'] == 'amd'
    assert [h['name'] for h in ok(200, 'GET', '/api/q/free-hosts')] == ['fcstor007', 'fstor007']
    assert ok(200, 'GET', '/api/q/login/amd')['logins'][0]['method'] == 'ssh'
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

    ok(200, 'PATCH', '/api/session_use/50', body={'ended_at': now})
    test_checkout(now)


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
