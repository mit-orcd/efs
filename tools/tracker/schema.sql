-- Session tracking database. Model: docs/design/session-tracking-erm-20261211.md
-- host_login says how to log in. Never store a password, key, token or Duo answer.
-- Explanations go in rule.text; other cells stay short.

CREATE TABLE work_item (
    id           TEXT NOT NULL PRIMARY KEY,
    title        TEXT NOT NULL,
    state        TEXT NOT NULL,
    blocks_alpha TEXT,
    kind         TEXT
);

CREATE TABLE session (
    id         TEXT NOT NULL PRIMARY KEY,
    title      TEXT NOT NULL,
    agent      TEXT NOT NULL,
    model      TEXT,
    parent_id  TEXT REFERENCES session(id),
    branch     TEXT,
    state      TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at   TEXT
);

CREATE TABLE session_work (
    session_id   TEXT NOT NULL REFERENCES session(id),
    work_item_id TEXT NOT NULL REFERENCES work_item(id),
    role         TEXT NOT NULL,
    PRIMARY KEY (session_id, work_item_id, role)
);

CREATE TABLE rule (
    id   TEXT NOT NULL PRIMARY KEY,
    text TEXT NOT NULL
);

CREATE TABLE host (
    name        TEXT NOT NULL PRIMARY KEY,
    can_build   INTEGER NOT NULL CHECK (can_build IN (0, 1)),
    can_cluster INTEGER NOT NULL CHECK (can_cluster IN (0, 1)),
    long_runs   INTEGER NOT NULL CHECK (long_runs IN (0, 1)),
    store_root  TEXT,
    mount_root  TEXT,
    rdma_device TEXT,
    libfuse     TEXT,
    source_dir  TEXT,
    build_dir   TEXT,
    build_cmd   TEXT
);

CREATE TABLE host_login (
    alias     TEXT NOT NULL PRIMARY KEY,
    host_name TEXT NOT NULL REFERENCES host(name),
    method    TEXT NOT NULL,
    user_name TEXT,
    wrapper   TEXT
);

CREATE TABLE host_rule (
    host_name TEXT NOT NULL REFERENCES host(name),
    rule_id   TEXT NOT NULL REFERENCES rule(id),
    PRIMARY KEY (host_name, rule_id)
);

CREATE TABLE cluster (
    name         TEXT NOT NULL PRIMARY KEY,
    kind         TEXT NOT NULL,
    nodes        INTEGER NOT NULL,
    transport    TEXT,
    state        TEXT NOT NULL,
    build_commit TEXT
);

CREATE TABLE cluster_rule (
    cluster_name TEXT NOT NULL REFERENCES cluster(name),
    rule_id      TEXT NOT NULL REFERENCES rule(id),
    PRIMARY KEY (cluster_name, rule_id)
);

-- Clusters that cannot be held together although they share no host.
CREATE TABLE cluster_conflict (
    a TEXT NOT NULL REFERENCES cluster(name),
    b TEXT NOT NULL REFERENCES cluster(name),
    PRIMARY KEY (a, b),
    CHECK (a < b)
);

CREATE TABLE member (
    id           INTEGER PRIMARY KEY,
    cluster_name TEXT NOT NULL REFERENCES cluster(name),
    node_no      INTEGER NOT NULL,
    host_name    TEXT NOT NULL REFERENCES host(name),
    store_paths  TEXT,
    UNIQUE (cluster_name, node_no)
);

CREATE TABLE mount (
    host_name   TEXT NOT NULL REFERENCES host(name),
    mount_point TEXT NOT NULL,
    member_id   INTEGER NOT NULL REFERENCES member(id),
    PRIMARY KEY (host_name, mount_point)
);

-- A row with ended_at NULL is a hold.
CREATE TABLE session_use (
    id           INTEGER PRIMARY KEY,
    session_id   TEXT NOT NULL REFERENCES session(id),
    host_name    TEXT NOT NULL REFERENCES host(name),
    cluster_name TEXT REFERENCES cluster(name),
    purpose      TEXT NOT NULL,
    started_at   TEXT NOT NULL,
    ended_at     TEXT
);
