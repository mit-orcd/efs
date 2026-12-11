-- Session tracking database. Model: docs/design/session-tracking-erm-20261211.md
-- host_login says how to log in. Never store a password, key, token or Duo answer.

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

CREATE TABLE host (
    name         TEXT NOT NULL PRIMARY KEY,
    store_root   TEXT,
    mount_root   TEXT,
    rdma_device  TEXT,
    libfuse      TEXT,
    allowed_uses TEXT NOT NULL,
    restrictions TEXT,
    source_dir   TEXT,
    build_dir    TEXT,
    build_notes  TEXT
);

CREATE TABLE host_login (
    alias      TEXT NOT NULL PRIMARY KEY,
    host_name  TEXT NOT NULL REFERENCES host(name),
    method     TEXT NOT NULL,
    user_name  TEXT,
    wrapper    TEXT,
    human_step TEXT
);

CREATE TABLE cluster (
    name         TEXT NOT NULL PRIMARY KEY,
    owner        TEXT NOT NULL,
    standing     INTEGER NOT NULL CHECK (standing IN (0, 1)),
    build_commit TEXT,
    transport    TEXT,
    state        TEXT NOT NULL
);

CREATE TABLE member (
    id           INTEGER PRIMARY KEY,
    cluster_name TEXT NOT NULL REFERENCES cluster(name),
    node_no      INTEGER NOT NULL,
    host_name    TEXT NOT NULL REFERENCES host(name),
    store_paths  TEXT NOT NULL,
    UNIQUE (cluster_name, node_no)
);

CREATE TABLE mount (
    host_name   TEXT NOT NULL REFERENCES host(name),
    mount_point TEXT NOT NULL,
    member_id   INTEGER NOT NULL REFERENCES member(id),
    PRIMARY KEY (host_name, mount_point)
);

CREATE TABLE session_use (
    id           INTEGER PRIMARY KEY,
    session_id   TEXT NOT NULL REFERENCES session(id),
    host_name    TEXT NOT NULL REFERENCES host(name),
    cluster_name TEXT REFERENCES cluster(name),
    purpose      TEXT NOT NULL,
    started_at   TEXT NOT NULL,
    ended_at     TEXT
);
