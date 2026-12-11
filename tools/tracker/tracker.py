#!/usr/bin/env python3
"""Session tracker: a JSON API for agents and plain HTML forms, over SQLite.

No authentication, so it only ever binds 127.0.0.1. See README.md.
"""
import argparse
import json
import os
import sqlite3
import time
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

SCHEMA = (Path(__file__).resolve().parent / 'schema.sql').read_text()
SECRET_NOTE = 'host_login holds how to log in, never a password, key or token.'
MAX_BODY = 1 << 20

# name -> (takes an argument, SQL). 'login' is answered by host_detail().
QUERIES = {
    'work': (True, '''SELECT s.id AS session_id, s.title, s.agent, s.state, w.role, u.host_name
        FROM session_work w JOIN session s ON s.id = w.session_id
        LEFT JOIN session_use u ON u.session_id = s.id AND u.ended_at IS NULL
        WHERE w.work_item_id = ? ORDER BY s.id, w.role, u.host_name'''),
    'free-hosts': (False, '''SELECT * FROM host WHERE (can_build OR can_cluster)
        AND name NOT IN (SELECT host_name FROM session_use WHERE ended_at IS NULL) ORDER BY name'''),
    'login': (True, None),
    'clusters': (False, '''SELECT c.name AS cluster_name, c.kind, c.nodes, c.build_commit, c.transport, c.state,
        m.node_no, m.host_name AS member_host, t.host_name AS mount_host, t.mount_point
        FROM cluster c LEFT JOIN member m ON m.cluster_name = c.name
        LEFT JOIN mount t ON t.member_id = m.id
        ORDER BY c.name, m.node_no, t.host_name, t.mount_point'''),
    'host-sessions': (True, '''SELECT s.id AS session_id, s.title, s.agent, u.cluster_name, u.purpose,
        u.started_at, u.ended_at
        FROM session_use u JOIN session s ON s.id = u.session_id
        WHERE u.host_name = ? AND u.started_at < date('now', '+1 day')
        AND (u.ended_at IS NULL OR u.ended_at >= date('now'))
        ORDER BY u.started_at'''),
}
ACTIONS = {'POST /api/checkout': 'session_id, purpose, and cluster | kind | host; optional rdma, nodes',
           'POST /api/release': 'session_id, optional cluster | host',
           'GET /api/free': 'optional ?kind=', 'GET /api/held': ''}


class Fail(Exception):
    def __init__(self, status, message, held=None):
        super().__init__(message)
        self.status = status
        self.held = held


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


def describe(db):
    """Tables, columns and keys, read from the database itself."""
    tables = {}
    names = [r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]
    for t in names:
        info = db.execute(f'PRAGMA table_info("{t}")').fetchall()
        tables[t] = {
            'columns': [{'name': c['name'], 'type': c['type'], 'not_null': bool(c['notnull'] or c['pk'])} for c in info],
            'key': [c['name'] for c in sorted(info, key=lambda c: c['pk']) if c['pk']],
            'foreign_keys': [{'column': f['from'], 'table': f['table'], 'references': f['to']}
                             for f in db.execute(f'PRAGMA foreign_key_list("{t}")')],
        }
    return tables


def open_database(path):
    """Create a new database, or refuse one whose tables differ from schema.sql."""
    mem = sqlite3.connect(':memory:')
    mem.row_factory = sqlite3.Row
    mem.executescript(SCHEMA)
    want = describe(mem)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = connect(path)
    try:
        if not db.execute('SELECT 1 FROM sqlite_master').fetchone():
            db.executescript('BEGIN;' + SCHEMA + 'COMMIT;')
        if describe(db) != want:
            raise SystemExit(f'tracker: {path} does not match schema.sql; refusing to use it')
    finally:
        db.close()
    return want


# Row operations. Table and column names come only from `tables`; values are bound.

def check_columns(tables, table, names):
    known = {c['name'] for c in tables[table]['columns']}
    for n in names:
        if n not in known:
            raise Fail(400, f'unknown column: {n}')


def where_key(tables, table, raw):
    key = tables[table]['key']
    parts = raw.split('/', len(key) - 1)
    if len(parts) != len(key):
        raise Fail(404, table + ' key is ' + '/'.join(key))
    return ' AND '.join(f'"{k}" = ?' for k in key), [unquote(p) for p in parts]


def list_rows(db, tables, table, filters, limit=None):
    check_columns(tables, table, filters)
    sql = f'SELECT * FROM "{table}"'
    if filters:
        sql += ' WHERE ' + ' AND '.join(f'"{c}" = ?' for c in filters)
    sql += ' ORDER BY ' + ', '.join(f'"{k}"' for k in tables[table]['key'])
    args = list(filters.values())
    if limit is not None:
        sql += ' LIMIT ?'
        args.append(limit)
    return [dict(r) for r in db.execute(sql, args)]


def get_row(db, tables, table, raw):
    where, args = where_key(tables, table, raw)
    row = db.execute(f'SELECT * FROM "{table}" WHERE {where}', args).fetchone()
    if row is None:
        raise Fail(404, f'no such row in {table}')
    return dict(row)


def insert_row(db, tables, table, values):
    check_columns(tables, table, values)
    if values:
        cols = ', '.join(f'"{c}"' for c in values)
        marks = ', '.join('?' for _ in values)
        sql = f'INSERT INTO "{table}" ({cols}) VALUES ({marks})'
    else:
        sql = f'INSERT INTO "{table}" DEFAULT VALUES'
    rowid = db.execute(sql, list(values.values())).lastrowid
    return dict(db.execute(f'SELECT * FROM "{table}" WHERE rowid = ?', [rowid]).fetchone())


def update_row(db, tables, table, raw, values):
    check_columns(tables, table, values)
    if not values:
        raise Fail(400, 'no columns to update')
    get_row(db, tables, table, raw)  # 404 if absent
    where, args = where_key(tables, table, raw)
    sets = ', '.join(f'"{c}" = ?' for c in values)
    rowid = db.execute(f'SELECT rowid FROM "{table}" WHERE {where}', args).fetchone()[0]
    db.execute(f'UPDATE "{table}" SET {sets} WHERE rowid = ?', list(values.values()) + [rowid])
    # An integer primary key is the rowid, so a changed key moves it.
    key = tables[table]['key']
    if len(key) == 1 and tables[table]['columns'][0]['type'] == 'INTEGER' and key[0] in values:
        rowid = values[key[0]]
    return dict(db.execute(f'SELECT * FROM "{table}" WHERE rowid = ?', [rowid]).fetchone())


def delete_row(db, tables, table, raw):
    row = get_row(db, tables, table, raw)
    where, args = where_key(tables, table, raw)
    db.execute(f'DELETE FROM "{table}" WHERE {where}', args)
    return row


# Check-out and release. The caller holds the write lock (BEGIN IMMEDIATE), so what
# is read as free here is still free when the rows are inserted.

def now():
    return time.strftime('%Y-%m-%d %H:%M', time.gmtime())


def rows_of(db, sql, *args):
    return [dict(r) for r in db.execute(sql, args)]


def open_holds(db):
    return rows_of(db, '''SELECT u.session_id, s.agent, u.cluster_name AS cluster, u.host_name AS host, u.purpose,
        u.started_at AS since, round((julianday('now') - julianday(u.started_at)) * 24, 1) AS hours
        FROM session_use u JOIN session s ON s.id = u.session_id
        WHERE u.ended_at IS NULL ORDER BY u.started_at, u.cluster_name, u.host_name''')


def host_detail(db, name):
    """Everything an agent needs to start on a host."""
    found = rows_of(db, 'SELECT * FROM host WHERE name = ?', name)
    if not found:
        raise Fail(404, f'no such host: {name}')
    host = found[0]
    host['logins'] = rows_of(db, 'SELECT alias, method, user_name, wrapper FROM host_login '
                                 'WHERE host_name = ? ORDER BY alias', name)
    host['rules'] = rows_of(db, 'SELECT r.id, r.text FROM host_rule h JOIN rule r ON r.id = h.rule_id '
                                'WHERE h.host_name = ? ORDER BY r.id', name)
    return host


def cluster_hosts(db, name):
    return rows_of(db, 'SELECT host_name AS name, h.can_cluster, h.rdma_device FROM member m '
                       'JOIN host h ON h.name = m.host_name WHERE cluster_name = ? '
                       'GROUP BY host_name ORDER BY min(node_no)', name)


def blockers(db, name, holds):
    """Why this cluster cannot be handed out now, apart from its state. Empty: it can."""
    hosts = cluster_hosts(db, name)
    if not hosts:
        return ['it has no members']
    why = [h['name'] + ' has can_cluster=0' for h in hosts if not h['can_cluster']]
    names = {h['name'] for h in hosts}
    against = {r[0] for r in db.execute(
        'SELECT b FROM cluster_conflict WHERE a = ? UNION SELECT a FROM cluster_conflict WHERE b = ?', [name, name])}
    for h in holds:
        if h['cluster'] == name or h['host'] in names or h['cluster'] in against:
            text = f"{h['cluster'] or h['host']} is held by {h['session_id']} since {h['since']}"
            if text not in why:
                why.append(text)
    return why


def matching_clusters(db, kind=None, rdma=False, nodes=None):
    out = []
    for c in rows_of(db, 'SELECT * FROM cluster ORDER BY name'):
        if kind is not None and c['kind'] != kind:
            continue
        if nodes is not None and c['nodes'] != nodes:
            continue
        hosts = cluster_hosts(db, c['name'])
        c['rdma'] = int(bool(hosts) and all(h['rdma_device'] for h in hosts))
        if rdma and not c['rdma']:
            continue
        out.append(c)
    return out


def free_things(db, kind=None):
    holds = open_holds(db)
    clusters = [c for c in matching_clusters(db, kind)
                if c['state'] != 'down' and not blockers(db, c['name'], holds)]
    hosts = [] if kind else [r['name'] for r in rows_of(db, QUERIES['free-hosts'][1])]
    return {'clusters': clusters, 'hosts': hosts}


def text_value(body, name):
    value = body.get(name)
    if not isinstance(value, str) or not value.strip():
        raise Fail(400, f'{name} is required')
    return value


def check_session(db, body):
    session = text_value(body, 'session_id')
    if not db.execute('SELECT 1 FROM session WHERE id = ?', [session]).fetchone():
        raise Fail(400, f'unknown session: {session} (POST /api/session first)')
    return session


def check_out(db, body):
    unknown = set(body) - {'session_id', 'purpose', 'cluster', 'kind', 'host', 'rdma', 'nodes'}
    if unknown:
        raise Fail(400, 'unknown field: ' + ', '.join(sorted(unknown)))
    session = check_session(db, body)
    purpose = text_value(body, 'purpose')
    targets = [t for t in ('cluster', 'kind', 'host') if t in body]
    filtered = 'rdma' in body or 'nodes' in body
    if len(targets) > 1 or not (targets or filtered):
        raise Fail(400, 'give one of cluster, kind or host (or rdma / nodes)')
    if body.get('rdma', 0) not in (0, 1):
        raise Fail(400, 'rdma must be 0 or 1')
    if 'nodes' in body and not isinstance(body['nodes'], int):
        raise Fail(400, 'nodes must be a whole number')
    holds = open_holds(db)
    cluster = None
    if 'host' in body:
        if filtered:
            raise Fail(400, 'rdma and nodes pick a cluster, not a host')
        host = host_detail(db, text_value(body, 'host'))
        mine = [h for h in holds if h['host'] == host['name']]
        if not (host['can_build'] or host['can_cluster']):
            raise Fail(409, host['name'] + ' has can_build=0 and can_cluster=0', [])
        if mine:
            h = mine[0]
            raise Fail(409, f"{host['name']} is held by {h['session_id']} since {h['since']}", mine)
        hosts = [host['name']]
    else:
        kind = text_value(body, 'kind') if 'kind' in body else None
        candidates = matching_clusters(db, kind, bool(body.get('rdma')), body.get('nodes'))
        if 'cluster' in body:
            # Asked for by name: a cluster that is down may be held, for example to repair it.
            name = text_value(body, 'cluster')
            candidates = [c for c in candidates if c['name'] == name]
            if not candidates:
                raise Fail(404, f'no such cluster, or it does not match rdma / nodes: {name}')
        reasons = []
        for c in candidates:
            why = ['it is down'] if c['state'] == 'down' and 'cluster' not in body else []
            why += blockers(db, c['name'], holds)
            if not why:
                cluster = c
                break
            reasons.append(c['name'] + ': ' + ', '.join(why))
        if cluster is None:
            raise Fail(409, 'nothing free: ' + ('; '.join(reasons) or 'no cluster matches'), holds)
        hosts = [h['name'] for h in cluster_hosts(db, cluster['name'])]
        cluster['rules'] = rows_of(db, 'SELECT r.id, r.text FROM cluster_rule c JOIN rule r ON r.id = c.rule_id '
                                       'WHERE c.cluster_name = ? ORDER BY r.id', cluster['name'])
        cluster['members'] = rows_of(db, 'SELECT node_no, host_name, store_paths FROM member '
                                         'WHERE cluster_name = ? ORDER BY node_no', cluster['name'])
    since = now()
    for host in hosts:
        db.execute('INSERT INTO session_use (session_id, host_name, cluster_name, purpose, started_at) '
                   'VALUES (?, ?, ?, ?, ?)', [session, host, cluster and cluster['name'], purpose, since])
    return {'session_id': session, 'since': since, 'cluster': cluster,
            'hosts': [host_detail(db, h) for h in hosts]}


def release(db, body):
    unknown = set(body) - {'session_id', 'cluster', 'host'}
    if unknown:
        raise Fail(400, 'unknown field: ' + ', '.join(sorted(unknown)))
    if 'cluster' in body and 'host' in body:
        raise Fail(400, 'give cluster or host, not both')
    session = check_session(db, body)
    mine = [h for h in open_holds(db) if h['session_id'] == session]
    if 'cluster' in body:
        name = text_value(body, 'cluster')
        released = [h for h in mine if h['cluster'] == name]
        where, args = ' AND cluster_name = ?', [name]
    elif 'host' in body:
        name = text_value(body, 'host')
        released = [h for h in mine if h['host'] == name and h['cluster'] is None]
        where, args = ' AND host_name = ? AND cluster_name IS NULL', [name]
        part_of = [h['cluster'] for h in mine if h['host'] == name and h['cluster']]
        if not released and part_of:
            raise Fail(409, f'{name} is held as part of cluster {part_of[0]}: release the cluster', mine)
    else:
        name, released, where, args = 'anything', mine, '', []
    if not released:
        raise Fail(409, f'{session} does not hold {name}', mine)
    db.execute('UPDATE session_use SET ended_at = ? WHERE session_id = ? AND ended_at IS NULL' + where,
               [now(), session] + args)
    return {'session_id': session, 'released': released}


# HTML

STYLE = """
:root{color-scheme:light dark;--bg:#f5f5f7;--card:#fff;--text:#1d1d1f;--muted:#55555a;--line:#e3e3e8;
--link:#0062c4;--field:#fff;--edge:#8e8e93;--primary:#0066cc;--quiet:#e9e9ee;--danger:#9f1f18;--danger-bg:#fde7e5;
--ok:#14532d;--ok-bg:#dcf5e3;--tint-l:90%;--tint-s:70%}
@media (prefers-color-scheme:dark){:root{--bg:#161618;--card:#222225;--text:#f2f2f4;--muted:#b4b4bb;--line:#36363b;
--link:#7ab8ff;--field:#1a1a1d;--edge:#77777f;--primary:#0a63c2;--quiet:#37373d;--danger:#ffb4ab;--danger-bg:#4a211e;
--ok:#b7f0c8;--ok-bg:#173d27;--tint-l:23%;--tint-s:30%}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);line-height:1.45;
font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",sans-serif;font-size:15px}
a{color:var(--link);text-decoration:none}
a:hover{text-decoration:underline}
:focus-visible{outline:3px solid var(--link);outline-offset:2px}
nav{background:var(--card);border-bottom:1px solid var(--line);padding:10px 20px;display:flex;flex-wrap:wrap;gap:4px 6px;align-items:center}
nav strong{margin-right:14px}
nav a{padding:4px 10px;border-radius:999px;color:var(--text)}
nav a[aria-current]{background:hsl(var(--h) var(--tint-s) var(--tint-l));font-weight:600}
main{max-width:1080px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:28px;letter-spacing:-.02em;margin:0 0 20px}
.card{background:var(--card);border-radius:14px;box-shadow:0 1px 3px rgba(0,0,0,.08);margin-bottom:24px;overflow:hidden}
.band{background:hsl(var(--h) var(--tint-s) var(--tint-l));padding:12px 20px;margin:0;font-size:17px;font-weight:600}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;vertical-align:top;padding:10px 14px;border-bottom:1px solid var(--line)}
th{color:var(--muted);font-size:12px;font-weight:600;white-space:nowrap}
td{white-space:pre-wrap;min-width:9em;max-width:26em;overflow-wrap:break-word}
th.actions,td.actions{position:sticky;right:0;min-width:0;white-space:nowrap;background:var(--card);box-shadow:-1px 0 var(--line)}
tr:last-child td{border-bottom:0}
.pad{padding:20px}
.empty{color:var(--muted);padding:20px;margin:0}
label{display:block;font-weight:600;font-size:13px;margin:16px 0 5px}
label:first-child{margin-top:0}
.req{color:var(--danger);font-weight:500;margin-left:6px}
.hint{color:var(--muted);font-weight:400;margin-left:6px}
textarea,select{font:inherit;color:var(--text);background:var(--field);border:1px solid var(--edge);border-radius:9px;padding:8px 11px;max-width:100%}
textarea{resize:vertical}
select{min-width:14em}
.buttons{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:22px 0 0}
button,.button{font:inherit;font-weight:600;border:0;border-radius:999px;padding:8px 18px;cursor:pointer;background:var(--quiet);color:var(--text);display:inline-block}
.primary{background:var(--primary);color:#fff}
.danger{background:var(--danger-bg);color:var(--danger)}
.small{padding:3px 12px;font-size:13px}
form.inline{display:inline;margin-left:6px}
.alert,.done{border-radius:12px;padding:12px 18px;margin:0 0 20px;font-weight:500}
.alert{background:var(--danger-bg);color:var(--danger)}
.done{background:var(--ok-bg);color:var(--ok)}
ul.tables{list-style:none;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:14px}
ul.tables li{background:hsl(var(--h) var(--tint-s) var(--tint-l));border-radius:14px;padding:18px 20px}
ul.tables a{font-weight:600;color:var(--text)}
"""

# The fixed values the model page lists. A stored value outside the list is still offered.
CHOICES = {
    ('work_item', 'state'): ('OPEN', 'VERIFY', 'FIXED', 'VERIFIED'),
    ('work_item', 'blocks_alpha'): ('yes', 'no', 'unstated'),
    ('session', 'state'): ('running', 'idle', 'done', 'stopped'),
    ('session_work', 'role'): ('fix', 'review', 'gate'),
    ('host_login', 'method'): ('ssh', 'orcd-wrapper', 'wsl'),
    ('cluster', 'kind'): ('orcd-mini', 'orcd-micro', 'orcd-medium', 'local-mini', 'local-micro'),
    ('host', 'can_build'): ('0', '1'),
    ('host', 'can_cluster'): ('0', '1'),
    ('host', 'long_runs'): ('0', '1'),
    ('cluster', 'transport'): ('tcp', 'rdma'),
    ('cluster', 'state'): ('up', 'off', 'down'),
}
SELECT_LIMIT = 200
DONE = {'added': 'Row added.', 'saved': 'Changes saved.', 'deleted': 'Row deleted.',
        'checked-out': 'Checked out.', 'released': 'Released.'}


def hue(tables, table):
    return list(tables).index(table) * 360 // len(tables) if table in tables else 215


def page(tables, title, body, current=None):
    links = ''.join(f'<a href="/ui/{t}"' + (' aria-current="page"' if t == current else '') +
                    f'>{"In use" if t == "inuse" else t}</a>' for t in ['inuse'] + list(tables))
    return ('<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>' + escape(title) + '</title><style>' + STYLE + '</style>'
            f'<body style="--h:{hue(tables, current)}"><nav><strong><a href="/">EFS tracker</a></strong>' + links +
            '</nav><main><h1>' + escape(title) + '</h1>' + body + '</main></body></html>')


def url(table, row=None, key=()):
    out = '/ui/' + table
    if row is not None:
        out += '/' + '/'.join(quote(str(row[k]), safe='') for k in key)
    return out


def alert(message):
    return '<p class="alert" role="alert">' + escape(message) + '</p>' if message else ''


def card(heading, inner):
    return f'<section class="card"><h2 class="band">{heading}</h2>{inner}</section>'


def choices_for(db, spec, table, name):
    if (table, name) in CHOICES:
        return list(CHOICES[table, name])
    for f in spec['foreign_keys']:
        if f['column'] == name:
            rows = db.execute(f'SELECT "{f["references"]}" FROM "{f["table"]}" ORDER BY 1 LIMIT ?',
                              [SELECT_LIMIT]).fetchall()
            if len(rows) < SELECT_LIMIT:
                return [str(r[0]) for r in rows]
    return None


def field(db, tables, table, column, value):
    name = column['name']
    spec = tables[table]
    # SQLite numbers an integer primary key itself.
    auto = column['type'] == 'INTEGER' and spec['key'] == [name]
    required = column['not_null'] and not auto
    mark = '<span class="req">required</span>' if required else ''
    if auto and not value:
        mark = '<span class="hint">leave empty to number it automatically</span>'
    elif column['type'] == 'INTEGER' and not auto:
        mark += '<span class="hint">whole number</span>'
    attrs = f'id="f-{name}" name="{name}"' + (' required' if required else '')
    out = f'<label for="f-{name}">{name}{mark}</label>'
    choices = choices_for(db, spec, table, name)
    if choices is None:
        # textarea, not input: an input silently drops newlines. The parser eats the first "\n".
        lines = value.split('\n')
        cols = 12 if column['type'] == 'INTEGER' else min(max(max(map(len, lines)) + 4, 32), 80)
        rows = min(sum(len(line) // cols + 1 for line in lines), 12)
        return out + f'<textarea {attrs} rows="{rows}" cols="{cols}">\n{escape(value)}</textarea>'
    if value and value not in choices:
        choices.append(value)
    options = '<option value="">' + ('choose one' if required else 'none') + '</option>'
    for c in choices:
        selected = ' selected' if c == value else ''
        options += f'<option value="{escape(c)}"{selected}>{escape(c)}</option>'
    return out + f'<select {attrs}>{options}</select>'


def row_form(db, tables, table, action, row, button, extra=''):
    out = ['<form class="pad" method="post" action="' + escape(action) + '">']
    for c in tables[table]['columns']:
        value = '' if row.get(c['name']) is None else str(row[c['name']])
        out.append(field(db, tables, table, c, value))
    out.append(f'<p class="buttons"><button class="primary">{button}</button>{extra}</p></form>')
    return ''.join(out)


def note(table):
    return '<p><strong>' + SECRET_NOTE + '</strong></p>' if table == 'host_login' else ''


def table_page(db, tables, table, banner='', typed=None):
    spec = tables[table]
    names = [c['name'] for c in spec['columns']]
    rows = list_rows(db, tables, table, {})
    if rows:
        out = ['<div class="scroll"><table><tr>', ''.join(f'<th>{n}</th>' for n in names), '<th class="actions">actions</th></tr>']
        for row in rows:
            link = escape(url(table, row, spec['key']))
            out.append('<tr>' + ''.join('<td>' + escape('' if row[n] is None else str(row[n])) + '</td>'
                                        for n in names))
            out.append(f'<td class="actions"><a class="button small" href="{link}">edit</a>'
                       f'<form class="inline" action="{link}"><input type="hidden" name="delete" value="1">'
                       '<button class="danger small">delete</button></form></td></tr>')
        listing = ''.join(out) + '</table></div>'
    else:
        listing = '<p class="empty">Nothing here yet. Add the first row below.</p>'
    count = '1 row' if len(rows) == 1 else f'{len(rows)} rows'
    form = row_form(db, tables, table, url(table), typed or {}, 'add')
    # A failed add shows its error right above the form that holds what was typed.
    return page(tables, table, (banner if typed is None else '') + note(table) + card(count, listing) +
                (banner if typed is not None else '') + card('add a row', form), table)


def edit_page(db, tables, table, action, row, banner=''):
    extra = (f'<a class="button" href="/ui/{table}">cancel</a>'
             f'<a class="button danger" href="{escape(action)}?delete=1">delete</a>')
    form = row_form(db, tables, table, action, row, 'save', extra)
    return page(tables, f'edit {table}', banner + note(table) + card('row', form), table)


def delete_page(tables, table, action, row, banner=''):
    shown = ''.join('<tr><th>' + k + '</th><td>' + escape('' if v is None else str(v)) + '</td></tr>'
                    for k, v in row.items())
    inner = (f'<div class="scroll"><table>{shown}</table></div>'
             f'<form class="pad" method="post" action="{escape(action)}?delete=1"><p class="buttons">'
             f'<button class="danger">yes, delete this row</button><a class="button" href="/ui/{table}">cancel</a>'
             '</p></form>')
    return page(tables, f'delete from {table}?', banner + card('this cannot be undone', inner), table)


def done_banner(query):
    message = DONE.get(query.get('done', [''])[0])
    return f'<p class="done" role="status">{message}</p>' if message else ''


def options(values):
    return ''.join(f'<option value="{escape(v)}">{escape(label)}</option>' for v, label in values)


def inuse_page(db, tables, banner=''):
    groups = {}
    for h in open_holds(db):
        what = ('cluster', h['cluster']) if h['cluster'] else ('host', h['host'])
        groups.setdefault((h['session_id'], what, h['purpose'], h['since']), []).append(h['host'])
    if groups:
        out = ['<div class="scroll"><table><tr><th>what</th><th>hosts</th><th>session</th><th>purpose</th>'
               '<th>since (UTC)</th><th class="actions">actions</th></tr>']
        for (session, (kind, name), purpose, since), hosts in groups.items():
            cells = ''.join('<td>' + escape(v) + '</td>'
                            for v in (name, ', '.join(hosts), session, purpose, since))
            out.append(f'<tr>{cells}<td class="actions"><form class="inline" method="post" action="/ui/inuse">'
                       '<input type="hidden" name="action" value="release">'
                       f'<input type="hidden" name="session_id" value="{escape(session)}">'
                       f'<input type="hidden" name="{kind}" value="{escape(name)}">'
                       '<button class="danger small">release</button></form></td></tr>')
        listing = ''.join(out) + '</table></div>'
    else:
        listing = '<p class="empty">Nothing is checked out.</p>'
    column = lambda sql: [r[0] for r in db.execute(sql)]
    what = ('<option value="">choose one</option><optgroup label="any free of a kind">' +
            options(('kind:' + k, k) for k in column('SELECT DISTINCT kind FROM cluster ORDER BY 1')) +
            '</optgroup><optgroup label="cluster">' +
            options(('cluster:' + c, c) for c in column('SELECT name FROM cluster ORDER BY 1')) +
            '</optgroup><optgroup label="host">' +
            options(('host:' + h, h) for h in column('SELECT name FROM host ORDER BY 1')) + '</optgroup>')
    sessions = '<option value="">choose one</option>' + options(
        (i, i) for i in column('SELECT id FROM session ORDER BY 1'))
    form = ('<form class="pad" method="post" action="/ui/inuse"><input type="hidden" name="action" value="checkout">'
            f'<label for="f-what">what<span class="req">required</span></label><select id="f-what" name="what" required>{what}</select>'
            f'<label for="f-session">session<span class="req">required</span></label><select id="f-session" name="session_id" required>{sessions}</select>'
            '<label for="f-purpose">purpose<span class="req">required</span></label><textarea id="f-purpose" name="purpose" rows="1" cols="32" required></textarea>'
            '<p class="buttons"><button class="primary">check out</button></p></form>')
    count = '1 hold' if len(groups) == 1 else f'{len(groups)} holds'
    return page(tables, 'In use', banner + card(count, listing) + card('check out', form), 'inuse')


class Handler(BaseHTTPRequestHandler):
    db_path = ''
    tables = {}

    def send(self, status, body, kind='application/json', location=None):
        data = body.encode()
        self.send_response(status)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        if location:
            self.send_header('Location', location)
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        if self.raw is None:
            self.raw = self.read_body()
        return self.raw

    def read_body(self):
        try:
            n = int(self.headers.get('Content-Length', 0))
        except ValueError:
            n = -1
        if not 0 <= n <= MAX_BODY:
            raise Fail(400, 'bad Content-Length')
        return self.rfile.read(n).decode('utf-8')

    def json_body(self):
        # Requiring this type keeps a web page from posting here without a CORS preflight.
        if self.headers.get_content_type() != 'application/json':
            raise Fail(400, 'Content-Type must be application/json')
        try:
            values = json.loads(self.body())
        except ValueError:
            raise Fail(400, 'body is not JSON')
        if not isinstance(values, dict):
            raise Fail(400, 'body must be a JSON object')
        for name, v in values.items():
            if v is not None and not isinstance(v, (str, int, float)):
                raise Fail(400, f'column {name}: value must be a string, number or null')
        return values

    def check_origin(self):
        """No login, so refuse other web sites: a rebound DNS name, or a cross-site POST."""
        port = self.server.server_address[1]
        hosts = (f'127.0.0.1:{port}', f'localhost:{port}')
        if self.headers.get('Host') not in hosts:
            raise Fail(403, 'bad Host header')
        origin = self.headers.get('Origin')
        if self.command != 'GET' and origin is not None and origin not in ['http://' + h for h in hosts]:
            raise Fail(403, 'cross-origin request refused')

    def handle_any(self):
        parts = urlsplit(self.path)
        is_api = parts.path == '/api' or parts.path.startswith('/api/')
        self.raw = None
        try:
            self.check_origin()
            if self.command != 'GET':
                self.body()  # read before taking the lock
            db = connect(self.db_path)
            try:
                with db:  # one transaction per request
                    if self.command != 'GET':
                        # Take the write lock before reading, or two check-outs both see "free".
                        db.execute('BEGIN IMMEDIATE')
                    if is_api:
                        status, result = self.api(db, parts)
                        reply = (status, json.dumps(result, indent=1))
                    else:
                        reply = self.ui(db, parts)
            finally:
                db.close()
        except Fail as e:
            self.error(is_api, e.status, str(e), e.held)
        except sqlite3.IntegrityError as e:
            self.error(is_api, 409, str(e))
        except (sqlite3.Error, OverflowError, UnicodeError) as e:
            self.error(is_api, 400, str(e))
        else:
            # sent only after the commit above
            self.send(*reply)

    do_GET = do_POST = do_PATCH = do_DELETE = handle_any

    def error(self, is_api, status, message, held=None):
        if is_api:
            reply = {'error': message}
            if held is not None:
                reply['held'] = held
            self.send(status, json.dumps(reply, indent=1))
        else:
            self.send(status, page(self.tables, 'error', alert(message)), 'text/html')

    def table(self, name):
        if name not in self.tables:
            raise Fail(404, f'unknown table: {name}')
        return name

    def api(self, db, parts):
        path = parts.path[len('/api/'):]
        method = self.command
        if not path:
            if method != 'GET':
                raise Fail(405, 'read only')
            return 200, {'tables': self.tables, 'actions': ACTIONS,
                         'queries': ['/api/q/' + n + ('/<arg>' if a else '') for n, (a, _) in QUERIES.items()]}
        name, slash, raw = path.partition('/')
        if name in ('checkout', 'release') and not slash:
            if method != 'POST':
                raise Fail(405, 'POST only')
            return 200, (check_out if name == 'checkout' else release)(db, self.json_body())
        if name in ('free', 'held') and not slash:
            if method != 'GET':
                raise Fail(405, 'read only')
            if name == 'held':
                return 200, open_holds(db)
            return 200, free_things(db, parse_qs(parts.query).get('kind', [None])[0])
        if name == 'q':
            query, _, arg = raw.partition('/')
            if method != 'GET':
                raise Fail(405, 'read only')
            if query not in QUERIES or bool(arg) != QUERIES[query][0]:
                raise Fail(404, f'unknown query: {raw}')
            needs_arg, sql = QUERIES[query]
            if query == 'login':
                return 200, host_detail(db, unquote(arg))
            return 200, [dict(r) for r in db.execute(sql, [unquote(arg)] if needs_arg else [])]
        table = self.table(name)
        if not slash:
            if method == 'GET':
                filters = {k: v[-1] for k, v in parse_qs(parts.query, keep_blank_values=True).items()}
                limit = filters.pop('limit', None)
                if limit is not None:
                    if not limit.isdigit():
                        raise Fail(400, 'limit must be a whole number')
                    limit = int(limit)
                return 200, list_rows(db, self.tables, table, filters, limit)
            if method == 'POST':
                return 201, insert_row(db, self.tables, table, self.json_body())
        else:
            if method == 'GET':
                return 200, get_row(db, self.tables, table, raw)
            if method == 'PATCH':
                return 200, update_row(db, self.tables, table, raw, self.json_body())
            if method == 'DELETE':
                return 200, delete_row(db, self.tables, table, raw)
        raise Fail(405, f'{method} not allowed here')

    def ui(self, db, parts):
        """Returns the arguments for send()."""
        if self.command not in ('GET', 'POST'):
            raise Fail(405, 'GET or POST only')
        if parts.path == '/' and self.command == 'GET':
            items = ''
            for t in self.tables:
                count = db.execute('SELECT count(*) FROM "' + t + '"').fetchone()[0]
                items += f'<li style="--h:{hue(self.tables, t)}"><a href="/ui/{t}">{t}</a>: {count} rows</li>'
            body = ('<p><a class="button primary" href="/ui/inuse">In use: check out and release</a></p>'
                    '<ul class="tables">' + items + '</ul><p><a href="/api">API</a></p>')
            return 200, page(self.tables, 'EFS tracker', body), 'text/html'
        if not parts.path.startswith('/ui/'):
            raise Fail(404, 'no such page')
        name, slash, raw = parts.path[len('/ui/'):].partition('/')
        if name == 'inuse' and not slash:
            return self.inuse(db, parts)
        table = self.table(name)
        spec = self.tables[table]
        query = parse_qs(parts.query)
        deleting = 'delete' in query
        if self.command == 'GET':
            if not slash:
                return 200, table_page(db, self.tables, table, done_banner(query)), 'text/html'
            row = get_row(db, self.tables, table, raw)
            action = url(table, row, spec['key'])
            if deleting:
                return 200, delete_page(self.tables, table, action, row), 'text/html'
            return 200, edit_page(db, self.tables, table, action, row), 'text/html'
        form = {k: v[-1].replace('\r\n', '\n')
                for k, v in parse_qs(self.body(), keep_blank_values=True).items()}
        try:
            if slash and deleting:
                delete_row(db, self.tables, table, raw)
                done = 'deleted'
            elif slash:
                # shortcut: saves every field, so it overwrites an agent's change made while the form was open.
                update_row(db, self.tables, table, raw, {k: v if v != '' else None for k, v in form.items()})
                done = 'saved'
            else:
                insert_row(db, self.tables, table, {k: v for k, v in form.items() if v != ''})
                done = 'added'
        except (Fail, sqlite3.Error, OverflowError) as e:
            # The failed statement changed nothing; show the form again with the reason.
            status = e.status if isinstance(e, Fail) else 409 if isinstance(e, sqlite3.IntegrityError) else 400
            if status == 404:
                raise
            banner = alert('Not saved: ' + str(e))
            if not slash:
                body = table_page(db, self.tables, table, banner, form)
            elif deleting:
                body = delete_page(self.tables, table, parts.path, get_row(db, self.tables, table, raw),
                                   alert('Not deleted: ' + str(e)))
            else:
                body = edit_page(db, self.tables, table, parts.path, form, banner)
            return status, body, 'text/html'
        return 303, '', 'text/html', f'/ui/{table}?done={done}'


    def inuse(self, db, parts):
        if self.command == 'GET':
            return 200, inuse_page(db, self.tables, done_banner(parse_qs(parts.query))), 'text/html'
        form = {k: v[-1] for k, v in parse_qs(self.body()).items()}
        action = form.pop('action', '')
        try:
            if action == 'release':
                release(db, form)
                done = 'released'
            elif action == 'checkout':
                kind, _, name = form.pop('what', '').partition(':')
                if kind not in ('kind', 'cluster', 'host'):
                    raise Fail(400, 'choose what to check out')
                form[kind] = name
                check_out(db, form)
                done = 'checked-out'
            else:
                raise Fail(400, 'unknown action')
        except Fail as e:
            return e.status, inuse_page(db, self.tables, alert(str(e))), 'text/html'
        return 303, '', 'text/html', '/ui/inuse?done=' + done


def main():
    ap = argparse.ArgumentParser(description='EFS session tracker, on 127.0.0.1 only')
    ap.add_argument('--db', default=os.environ.get('EFS_TRACKER_DB') or '~/efs-artifacts/tracker.db')
    ap.add_argument('--port', type=int, default=8765)
    args = ap.parse_args()
    if 17000 <= args.port <= 17999:
        ap.error('ports 17000 to 17999 belong to live clusters')
    Handler.db_path = os.path.expanduser(args.db)
    Handler.tables = open_database(Handler.db_path)
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(f'tracker: http://127.0.0.1:{server.server_address[1]}/ database {Handler.db_path}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
