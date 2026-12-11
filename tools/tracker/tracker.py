#!/usr/bin/env python3
"""Session tracker: a JSON API for agents and plain HTML forms, over SQLite.

No authentication, so it only ever binds 127.0.0.1. See README.md.
"""
import argparse
import json
import os
import sqlite3
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

SCHEMA = (Path(__file__).resolve().parent / 'schema.sql').read_text()
SECRET_NOTE = 'host_login holds how to log in, never a password, key or token.'
MAX_BODY = 1 << 20

# Selects the standing clusters that still exist, for member rows `m`.
STANDING = "JOIN cluster c ON c.name = m.cluster_name WHERE c.standing = 1 AND c.state <> 'removed'"
# name -> (takes an argument, SQL)
QUERIES = {
    'work': (True, '''SELECT s.id AS session_id, s.title, s.agent, s.state, w.role, u.host_name
        FROM session_work w JOIN session s ON s.id = w.session_id
        LEFT JOIN session_use u ON u.session_id = s.id AND u.ended_at IS NULL
        WHERE w.work_item_id = ? ORDER BY s.id, w.role, u.host_name'''),
    'free-hosts': (False, f'''SELECT * FROM host WHERE name NOT IN (
        SELECT m.host_name FROM member m {STANDING}
        UNION SELECT t.host_name FROM mount t JOIN member m ON m.id = t.member_id {STANDING})
        ORDER BY name'''),
    'login': (True, '''SELECT h.name AS host_name, h.store_root, h.mount_root, h.allowed_uses, h.restrictions,
        l.alias, l.method, l.user_name, l.wrapper, l.human_step
        FROM host h LEFT JOIN host_login l ON l.host_name = h.name
        WHERE h.name = ? ORDER BY l.alias'''),
    'clusters': (False, '''SELECT c.name AS cluster_name, c.owner, c.standing, c.build_commit, c.transport, c.state,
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


class Fail(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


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


# HTML

def page(title, body):
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><title>' + escape(title) + '</title>'
            '<style>body{font-family:sans-serif;margin:2em}table{border-collapse:collapse}'
            'td,th{border:1px solid #999;padding:4px 8px;text-align:left;vertical-align:top;white-space:pre-wrap}'
            'label{display:block;margin-top:8px}form.inline{display:inline}</style>'
            '<p><a href="/">tables</a></p><h1>' + escape(title) + '</h1>' + body + '</html>')


def url(table, row=None, key=()):
    out = '/ui/' + table
    if row is not None:
        out += '/' + '/'.join(quote(str(row[k]), safe='') for k in key)
    return out


def row_form(spec, action, row, button):
    out = ['<form method="post" action="' + escape(action) + '">']
    for c in spec['columns']:
        name = c['name']
        value = '' if row.get(name) is None else str(row[name])
        hint = c['type'] + (', required' if c['not_null'] and not (c['type'] == 'INTEGER' and name == 'id') else '')
        # textarea, not input: an input silently drops newlines. The parser eats the first "\n".
        out.append(f'<label for="f-{name}">{name} ({hint})</label>'
                   f'<textarea id="f-{name}" name="{name}" rows="1" cols="70">\n{escape(value)}</textarea>')
    out.append(f'<p><button>{button}</button></p></form>')
    return ''.join(out)


def note(table):
    return '<p><strong>' + SECRET_NOTE + '</strong></p>' if table == 'host_login' else ''


def table_page(db, tables, table):
    spec = tables[table]
    names = [c['name'] for c in spec['columns']]
    out = [note(table), '<table><tr>', ''.join(f'<th>{n}</th>' for n in names), '<th>actions</th></tr>']
    for row in list_rows(db, tables, table, {}):
        link = escape(url(table, row, spec['key']))
        out.append('<tr>' + ''.join('<td>' + escape('' if row[n] is None else str(row[n])) + '</td>' for n in names))
        out.append(f'<td><a href="{link}">edit</a> <form class="inline" action="{link}">'
                   '<input type="hidden" name="delete" value="1"><button>delete</button></form></td></tr>')
    out.append('</table><h2>add</h2>' + row_form(spec, url(table), {}, 'add'))
    return page(table, ''.join(out))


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
        try:
            self.check_origin()
            db = connect(self.db_path)
            try:
                with db:  # one transaction per request
                    if is_api:
                        status, result = self.api(db, parts)
                        reply = (status, json.dumps(result, indent=1))
                    else:
                        reply = self.ui(db, parts)
            finally:
                db.close()
        except Fail as e:
            self.error(is_api, e.status, str(e))
        except sqlite3.IntegrityError as e:
            self.error(is_api, 409, str(e))
        except (sqlite3.Error, OverflowError, UnicodeError) as e:
            self.error(is_api, 400, str(e))
        else:
            # sent only after the commit above
            self.send(*reply)

    do_GET = do_POST = do_PATCH = do_DELETE = handle_any

    def error(self, is_api, status, message):
        if is_api:
            self.send(status, json.dumps({'error': message}))
        else:
            self.send(status, page('error', '<p>' + escape(message) + '</p>'), 'text/html')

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
            return 200, {'tables': self.tables,
                         'queries': ['/api/q/' + n + ('/<arg>' if a else '') for n, (a, _) in QUERIES.items()]}
        name, slash, raw = path.partition('/')
        if name == 'q':
            query, _, arg = raw.partition('/')
            if method != 'GET':
                raise Fail(405, 'read only')
            if query not in QUERIES or bool(arg) != QUERIES[query][0]:
                raise Fail(404, f'unknown query: {raw}')
            needs_arg, sql = QUERIES[query]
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
                items += f'<li><a href="/ui/{t}">{t}</a>: {count} rows</li>'
            return 200, page('EFS tracker', '<ul>' + items + '</ul><p><a href="/api">API</a></p>'), 'text/html'
        if not parts.path.startswith('/ui/'):
            raise Fail(404, 'no such page')
        name, slash, raw = parts.path[len('/ui/'):].partition('/')
        table = self.table(name)
        spec = self.tables[table]
        deleting = 'delete' in parse_qs(parts.query)
        if self.command == 'GET':
            if not slash:
                return 200, table_page(db, self.tables, table), 'text/html'
            row = get_row(db, self.tables, table, raw)
            action = url(table, row, spec['key'])
            if deleting:
                shown = ''.join('<tr><th>' + k + '</th><td>' + escape('' if v is None else str(v)) + '</td></tr>'
                                for k, v in row.items())
                return 200, page(f'delete from {table}?', f'<table>{shown}</table>'
                                 f'<form method="post" action="{escape(action)}?delete=1">'
                                 '<p><button>yes, delete this row</button> '
                                 f'<a href="/ui/{table}">cancel</a></p></form>'), 'text/html'
            return 200, page(f'edit {table}', note(table) + row_form(spec, action, row, 'save')), 'text/html'
        form = {k: v[-1].replace('\r\n', '\n')
                for k, v in parse_qs(self.body(), keep_blank_values=True).items()}
        if slash and deleting:
            delete_row(db, self.tables, table, raw)
        elif slash:
            # shortcut: saves every field, so it overwrites an agent's change made while the form was open.
            update_row(db, self.tables, table, raw, {k: v if v != '' else None for k, v in form.items()})
        else:
            insert_row(db, self.tables, table, {k: v for k, v in form.items() if v != ''})
        return 303, '', 'text/html', '/ui/' + table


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
