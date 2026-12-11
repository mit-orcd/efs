# Session tracking: entity-relationship model (Dec 11, 2026)

An entity-relationship model (ERM) lists the tables of a database and how they connect. This one records which agent session works on which K row (a numbered defect or task), and which session has checked out which host or cluster. Built in [`tools/tracker/`](../../tools/tracker/README.md). **Login data says how to log in. It never holds a password, key, token or Duo answer.**

```mermaid
erDiagram
    work_item { text id PK }
    session { text id PK
        text parent_id FK }
    session_work { text session_id PK,FK
        text work_item_id PK,FK
        text role PK }
    rule { text id PK }
    host { text name PK }
    host_login { text alias PK
        text host_name FK }
    host_rule { text host_name PK,FK
        text rule_id PK,FK }
    cluster { text name PK }
    cluster_rule { text cluster_name PK,FK
        text rule_id PK,FK }
    cluster_conflict { text a PK,FK
        text b PK,FK }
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
    host ||--o{ host_rule : "obeys"
    rule ||--o{ host_rule : "applies to"
    cluster ||--o{ cluster_rule : "obeys"
    rule ||--o{ cluster_rule : "applies to"
    cluster ||--o{ cluster_conflict : "excludes"
    cluster ||--o{ member : "has"
    host ||--o{ member : "runs"
    member ||--o{ mount : "serves"
    host ||--o{ mount : "holds"
    session ||--o{ session_use : "makes"
    host ||--o{ session_use : "used in"
    cluster |o--o{ session_use : "used in"
```

PK is primary key, FK is foreign key. All PK columns are NOT NULL. Times are UTC text, `YYYY-MM-DD HH:MM`. Cells stay short: explanations go in `rule.text`. Example values show the shape and are not current facts.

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

| `rule`: a restriction or instruction | type | meaning | example |
|---|---|---|---|
| id PK | TEXT | short id | `P17K` |
| text NOT NULL | TEXT | one sentence | `No ports 17000 to 17999.` |

| `host`: a machine and its EFS setup | type | meaning | example |
|---|---|---|---|
| name PK | TEXT | host name | `fcstor011` |
| can_build NOT NULL | INTEGER | 1 if sessions may build there, else 0 | `1` |
| can_cluster NOT NULL | INTEGER | 1 if sessions may run a cluster there, else 0 | `1` |
| long_runs NOT NULL | INTEGER | 1 if long runs are allowed, else 0 | `1` |
| store_root | TEXT | where stores (daemon data directories) go | `/data1/NN/<run>` |
| mount_root | TEXT | where client mounts go | `/data1/efs/mounts/<name>` |
| rdma_device | TEXT | RDMA (direct memory network) device, NULL if none is recorded | `mlx5_0` |
| libfuse | TEXT | libfuse (user-space file system library) used | `private 3.18` |
| source_dir | TEXT | where a source tree goes | `~/orcd/scratch/efs/<run>` |
| build_dir | TEXT | where it is built, NULL if built in place | NULL |
| build_cmd | TEXT | the build command line | `make libfuse && make` |

| `host_login`: one way in | type | meaning | example |
|---|---|---|---|
| alias PK | TEXT | ssh name, or the wrapper's host argument | `fcstor011` |
| host_name NOT NULL, FK host | TEXT | the host | `fcstor011` |
| method NOT NULL | TEXT | ssh, orcd-wrapper, wsl | `orcd-wrapper` |
| user_name | TEXT | remote account | `erbmi1` |
| wrapper | TEXT | command to run, NULL for plain ssh | `.claude/coord-scripts/orcd fcstor011 '<cmd>'` |

| `host_rule`, `cluster_rule`: which rules apply | type | meaning | example |
|---|---|---|---|
| host_name PK, FK host (or cluster_name PK, FK cluster) | TEXT | what it applies to | `nuc` |
| rule_id PK, FK rule | TEXT | the rule | `NO-LONG` |

| `cluster`: a named slot that can be checked out, running or not | type | meaning | example |
|---|---|---|---|
| name PK | TEXT | cluster name | `orcd-micro1` |
| kind NOT NULL | TEXT | orcd-mini, orcd-micro, orcd-medium, local-mini, local-micro | `orcd-micro` |
| nodes NOT NULL | INTEGER | member count | `3` |
| transport | TEXT | tcp or rdma | `rdma` |
| state NOT NULL | TEXT | up, off (not running, may be handed out), down (not picked) | `off` |
| build_commit | TEXT | source commit of the running build | `4c12fa1438a2` |

| `cluster_conflict`: two clusters that exclude each other | type | meaning | example |
|---|---|---|---|
| a PK, FK cluster | TEXT | the name that sorts first | `orcd-micro1` |
| b PK, FK cluster | TEXT | the other, with a < b so a pair is stored once | `orcd-mini` |

Clusters that share a host exclude each other without a row here.

| `member`: one `efsd` (EFS server daemon) | type | meaning | example |
|---|---|---|---|
| id PK | INTEGER | row number | `1` |
| cluster_name NOT NULL, FK cluster | TEXT | its cluster | `orcd-medium1` |
| node_no NOT NULL, UNIQUE with cluster_name | INTEGER | member number | `1` |
| host_name NOT NULL, FK host | TEXT | where it runs (one host may run several) | `fcstor007` |
| store_paths | TEXT | its stores, NULL if not fixed | `/data1/{01..14}` |

| `mount`: a client mount | type | meaning | example |
|---|---|---|---|
| host_name PK, FK host | TEXT | client host | `fstor007` |
| mount_point PK | TEXT | directory | `/data1/efs/mounts/a` |
| member_id NOT NULL, FK member | INTEGER | member it talks to, which also gives the cluster | `1` |

| `session_use`: who has what checked out | type | meaning | example |
|---|---|---|---|
| id PK | INTEGER | row number | `1` |
| session_id NOT NULL, FK session | TEXT | the session | `local_1111` |
| host_name NOT NULL, FK host | TEXT | the host, one row per host of a cluster | `amd` |
| cluster_name FK cluster | TEXT | the cluster checked out, NULL for a host alone | `local-micro-amd` |
| purpose NOT NULL | TEXT | what for | `K256` |
| started_at NOT NULL, ended_at | TEXT | time span; ended_at NULL is a hold | `2026-12-11 09:10`, NULL |

## Check-out

A cluster is free when it has no hold, none of its hosts has one, no conflicting cluster has one, and every one of its hosts has `can_cluster` = 1. A pick by kind also skips a cluster that is `down`; a check-out by name does not.

## Example questions

1. Who works on K339, and where? `session_work` (K339) → `session` → left join `session_use` on session_id (`ended_at` NULL) → host_name.
2. What is free now? `cluster` → `member` → `host`, minus anything with a `session_use` hold on it, on one of its hosts or on a cluster paired with it in `cluster_conflict`.
3. How do I log in to fcstor011, and what applies there? `host` (fcstor011) → `host_login` on host_name → `host_rule` → `rule`.
4. Which cluster runs which commit, with mounts where? `cluster` → `member` → left join `mount` on member_id.
5. Which sessions touched amd today? `session_use` (amd, `started_at < date('now','+1 day')`, `ended_at` NULL or `>= date('now')`) → `session`.

## Not modelled

- Secrets of any kind. History and audit beyond the ended `session_use` rows.
- Decisions (D numbers), links between K rows, owed work, evidence and test results. They stay in `docs/status/`.
- Commits, merges, worktree paths, ports in use, single disks, views, triggers, queues and expiry of holds.
