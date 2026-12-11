# Session tracking: entity-relationship model (Dec 11, 2026)

An entity-relationship model (ERM) lists the tables of a database and how they connect. This one, for a small SQLite database, records which agent session works on which K row (a numbered defect or task) and on which hosts. Built in [`tools/tracker/`](../../tools/tracker/README.md). **Login data says how to log in. It never holds a password, key, token or Duo answer.**

```mermaid
erDiagram
    work_item { text id PK }
    session { text id PK
        text parent_id FK }
    session_work { text session_id PK,FK
        text work_item_id PK,FK
        text role PK }
    host { text name PK }
    host_login { text alias PK
        text host_name FK }
    cluster { text name PK }
    member { integer id PK
        text cluster_name FK
        text host_name FK }
    mount { text host_name PK,FK
        text mount_point PK
        integer member_id FK }
    session_use { integer id PK
        text session_id FK
        text host_name FK
        text cluster_name FK }
    session |o--o{ session : "coordinates"
    session ||--o{ session_work : "does"
    work_item ||--o{ session_work : "gets"
    host ||--o{ host_login : "reached by"
    cluster ||--o{ member : "has"
    host ||--o{ member : "runs"
    member ||--o{ mount : "serves"
    host ||--o{ mount : "holds"
    session ||--o{ session_use : "makes"
    host ||--o{ session_use : "used in"
    cluster |o--o{ session_use : "used in"
```

PK is primary key, FK is foreign key. All PK columns are NOT NULL. Times are UTC text, `YYYY-MM-DD HH:MM`. Example values show the shape and are not current facts.

| `work_item`: a K row | type | meaning | example |
|---|---|---|---|
| id PK | TEXT | K number | `K339` |
| title NOT NULL | TEXT | one-line problem | `one writer runs at about 0.6 GB/s` |
| state NOT NULL | TEXT | OPEN, VERIFY, FIXED, VERIFIED | `OPEN` |
| blocks_alpha | TEXT | yes, no, unstated | `unstated` |
| kind | TEXT | area and type of problem | `client and server, write throughput` |

| `session`: one agent conversation | type | meaning | example |
|---|---|---|---|
| id PK | TEXT | session id | `local_1111` |
| title NOT NULL | TEXT | short name | `K339 write drill-down` |
| agent NOT NULL | TEXT | claude or codex | `claude` |
| model | TEXT | model name | `claude-sonnet-5-5` |
| parent_id FK session | TEXT | coordinator session, NULL for the top one | `local_3033649a` |
| branch | TEXT | Git branch | `claude/k339-drill` |
| state NOT NULL | TEXT | running, idle, done, stopped | `running` |
| started_at NOT NULL, ended_at | TEXT | lifetime, ended_at NULL while open | `2026-12-11 09:00`, NULL |

| `session_work`: who works on what | type | meaning | example |
|---|---|---|---|
| session_id PK, FK session | TEXT | the session | `local_1111` |
| work_item_id PK, FK work_item | TEXT | the K row | `K339` |
| role PK | TEXT | fix, review, gate | `fix` |

| `host`: a machine and its EFS setup | type | meaning | example |
|---|---|---|---|
| name PK | TEXT | host name | `fcstor011` |
| store_root | TEXT | where stores (daemon data directories) may go, NULL if none | `/data1/NN, NN 01 to 14` |
| mount_root | TEXT | where client mounts go | `/tmp/<dir>` |
| rdma_device | TEXT | RDMA (direct memory network) device, NULL means TCP only | `mlx5_0` |
| libfuse | TEXT | libfuse (user-space file system library): system or private build | `private` |
| allowed_uses NOT NULL | TEXT | builds, clusters, long runs | `clusters, long runs` |
| restrictions | TEXT | what not to do | `no ports 17000-17999` |
| source_dir | TEXT | where a source tree goes, as a pattern, and how it gets there | `~/orcd/scratch/efs/<run>, copied with git archive` |
| build_dir | TEXT | where it is built, NULL if built in place | NULL |
| build_notes | TEXT | how to build there: make line and variables, temporary directory, cleanup | `make libfuse first, then make` |

| `host_login`: one way in | type | meaning | example |
|---|---|---|---|
| alias PK | TEXT | ssh name, or the wrapper's host argument | `fcstor011` |
| host_name NOT NULL, FK host | TEXT | the host, which may have several logins | `fcstor011` |
| method NOT NULL | TEXT | ssh, orcd-wrapper, wsl | `orcd-wrapper` |
| user_name | TEXT | remote account | `erbmi1` |
| wrapper | TEXT | command to run, NULL for plain ssh | `.claude/coord-scripts/orcd fcstor011 '<cmd>'` |
| human_step | TEXT | what a person must do first, never the secret itself | `user reopens the shared ssh socket if it dropped` |

| `cluster`: an EFS cluster | type | meaning | example |
|---|---|---|---|
| name PK | TEXT | cluster name | `fcstor-four` |
| owner NOT NULL | TEXT | person or agent it belongs to | `codex` |
| standing NOT NULL | INTEGER | 1 if long-lived and reserved, 0 for a test run's own; no other value | `1` |
| build_commit | TEXT | source commit of the running build | `4c12fa1438a2` |
| transport | TEXT | tcp or rdma | `rdma` |
| state NOT NULL | TEXT | up, down, removed | `up` |

| `member`: one `efsd` (EFS server daemon) | type | meaning | example |
|---|---|---|---|
| id PK | INTEGER | row number | `1` |
| cluster_name NOT NULL, FK cluster | TEXT | its cluster | `fcstor-four` |
| node_no NOT NULL, UNIQUE with cluster_name | INTEGER | member number | `1` |
| host_name NOT NULL, FK host | TEXT | where it runs (one host may run several) | `fcstor007` |
| store_paths NOT NULL | TEXT | comma list; one text column because no query joins on a single path | `/data1/01/s,/data1/02/s` |

| `mount`: a client mount | type | meaning | example |
|---|---|---|---|
| host_name PK, FK host | TEXT | client host | `fstor007` |
| mount_point PK | TEXT | directory | `/data1/efs/mounts/a` |
| member_id NOT NULL, FK member | INTEGER | member it talks to, which also gives the cluster | `1` |

| `session_use`: who used which host | type | meaning | example |
|---|---|---|---|
| id PK | INTEGER | row number | `1` |
| session_id NOT NULL, FK session | TEXT | the session | `local_1111` |
| host_name NOT NULL, FK host | TEXT | the host, one row per host | `amd` |
| cluster_name FK cluster | TEXT | cluster used there, if any | NULL |
| purpose NOT NULL | TEXT | build, test run, gate, measurement | `build` |
| started_at NOT NULL, ended_at | TEXT | time span, ended_at NULL while in use | `2026-12-11 09:10`, NULL |

## Example questions

1. Who works on K339, and where? `session_work` (K339) → `session` → left join `session_use` on session_id (`ended_at` NULL) → host_name.
2. Which hosts are free of a standing cluster? `host` not in the host_names of `member` or of `mount` joined to `member`, both joined to `cluster` with standing = 1 and state <> 'removed'.
3. How do I log in to fcstor011, and where may stores go? `host` (fcstor011) → `host_login` on host_name.
4. Which cluster runs which commit, with mounts where? `cluster` → `member` → left join `mount` on member_id.
5. Which sessions touched amd today? `session_use` (amd, `started_at < date('now','+1 day')`, `ended_at` NULL or `>= date('now')`) → `session`.

## Not modelled

- Secrets of any kind. History and audit: a row holds the current value only.
- Decisions (D numbers), links between K rows, owed work, evidence and test results. They stay in `docs/status/`.
- Commits, merges, worktree paths, ports, single disks, lookup tables, views, triggers and host booking.
