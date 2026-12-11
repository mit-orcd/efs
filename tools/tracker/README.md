# Session tracker

A small web app over SQLite: which agent session works on which K row, on which hosts and clusters. The tables are described in [the model](../../docs/design/session-tracking-erm-20261211.md). Python standard library only.

**`host_login` holds how to log in, never a password, key or token.**

## Start

```bash
python3 tools/tracker/tracker.py
```

Then open <http://127.0.0.1:8765/> for the forms. Options: `--port` (default 8765, 17000 to 17999 refused) and `--db`.

The database file is `--db`, else `$EFS_TRACKER_DB`, else `~/efs-artifacts/tracker.db`. It is created if missing and starts empty. Never commit it. A file whose tables differ from `schema.sql` is refused.

There is no authentication. That is why the server binds `127.0.0.1` only and must never bind another address. It also refuses requests from other web sites (wrong `Host` or `Origin` header).

## If your database is older

A database made before `host` had `source_dir`, `build_dir` and `build_notes` is refused. Add them once, with `sqlite3 ~/efs-artifacts/tracker.db`:

```sql
ALTER TABLE host ADD COLUMN source_dir TEXT;
ALTER TABLE host ADD COLUMN build_dir TEXT;
ALTER TABLE host ADD COLUMN build_notes TEXT;
```

## API

JSON in and out. `GET /api` lists the tables, their columns, keys and the queries.

List rows, with optional equality filters and `limit`:

```bash
curl 'http://127.0.0.1:8765/api/work_item?state=OPEN&limit=20'
```

Insert (201, returns the row):

```bash
curl -H 'Content-Type: application/json' -d '{"id":"K339","title":"one writer is slow","state":"OPEN"}' http://127.0.0.1:8765/api/work_item
```

Get one row:

```bash
curl http://127.0.0.1:8765/api/work_item/K339
```

Update the given columns:

```bash
curl -X PATCH -H 'Content-Type: application/json' -d '{"state":"FIXED"}' http://127.0.0.1:8765/api/work_item/K339
```

Delete:

```bash
curl -X DELETE http://127.0.0.1:8765/api/work_item/K339
```

A key with several columns is written as `/`-separated parts in the order `GET /api` shows, for example `/api/session_work/local_1111/K339/fix`. Write a `/` inside any part but the last as `%2F`. A `/` in the last part may stay: `/api/mount/fstor007//data1/efs/mounts/a`.

Errors are `{"error": "..."}`: 400 bad request or unknown column, 404 unknown table or row, 409 a constraint or foreign key failed.

Times are UTC text, `YYYY-MM-DD HH:MM`. `ended_at` is null while something is still running.

## Common questions

| URL | answers |
|---|---|
| `/api/q/work/K339` | sessions on K339 and the hosts they use now |
| `/api/q/free-hosts` | hosts with no member or mount of a standing cluster |
| `/api/q/login/fcstor011` | how to log in, and where stores and mounts go |
| `/api/host/amd` | the whole host row, including where source goes and how to build |
| `/api/q/clusters` | each cluster's commit, members and mounts |
| `/api/q/host-sessions/amd` | sessions that used amd today (UTC) |

```bash
curl http://127.0.0.1:8765/api/q/free-hosts
```

## Test

```bash
python3 tests/test_tracker.py
```
