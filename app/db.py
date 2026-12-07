"""SQLite 持久化：口令表修订版本、口令、约束、换景、领单记录。

口令表以“修订编号”为单位存储；每个修订同时保存规范化后的完整 JSON 快照
（核查与领单以快照为准）和关系化明细行，便于直接用 SQL 核对。
"""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "cue_sheets.db"
DB_PATH = os.environ.get("DB_PATH", str(DEFAULT_DB_PATH))

# 写操作串行化，避免多线程下 SQLite 写锁竞争。
write_lock = threading.RLock()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS revision (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    number        INTEGER NOT NULL UNIQUE,          -- 口令表编号（修订号，从 1 递增）
    title         TEXT NOT NULL DEFAULT '',
    is_current    INTEGER NOT NULL DEFAULT 0,       -- 是否当前生效编号（至多一个）
    claim_state   TEXT NOT NULL DEFAULT 'open',     -- open=待领单 / claimed=已领单
    claimant      TEXT,
    claimed_at    TEXT,
    created_at    TEXT NOT NULL,
    payload_json  TEXT NOT NULL,                   -- 规范化口令表完整快照
    check_json    TEXT                              -- 提交时核查报告快照
);

CREATE TABLE IF NOT EXISTS cue (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    revision_id  INTEGER NOT NULL REFERENCES revision(id) ON DELETE CASCADE,
    code         TEXT NOT NULL,
    name         TEXT NOT NULL DEFAULT '',
    earliest     INTEGER NOT NULL,
    latest       INTEGER NOT NULL,
    position     INTEGER NOT NULL DEFAULT 0,
    UNIQUE(revision_id, code)
);

CREATE TABLE IF NOT EXISTS cue_constraint (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    revision_id   INTEGER NOT NULL REFERENCES revision(id) ON DELETE CASCADE,
    before_code   TEXT NOT NULL,
    after_code    TEXT NOT NULL,
    min_interval  INTEGER NOT NULL DEFAULT 0,
    position      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS scene_change (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    revision_id      INTEGER NOT NULL REFERENCES revision(id) ON DELETE CASCADE,
    code             TEXT NOT NULL,
    name             TEXT NOT NULL DEFAULT '',
    start_code       TEXT NOT NULL,
    finish_code      TEXT NOT NULL,
    lights_out_code  TEXT NOT NULL,
    lights_on_code   TEXT NOT NULL,
    position         INTEGER NOT NULL DEFAULT 0,
    UNIQUE(revision_id, code)
);

CREATE TABLE IF NOT EXISTS claim_log (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    revision_number  INTEGER NOT NULL,
    claimant         TEXT NOT NULL DEFAULT '',
    result           TEXT NOT NULL,   -- issued / already_claimed / blocked_exposed / stale_number / not_found
    detail_json      TEXT,
    created_at       TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cue_revision ON cue(revision_id);
CREATE INDEX IF NOT EXISTS idx_constraint_revision ON cue_constraint(revision_id);
CREATE INDEX IF NOT EXISTS idx_scene_revision ON scene_change(revision_id);
CREATE INDEX IF NOT EXISTS idx_claim_log_number ON claim_log(revision_number);
"""


def connect() -> sqlite3.Connection:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    """请求级连接：正常提交，异常回滚，最后关闭。"""
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with write_lock, db_session() as conn:
        conn.executescript(SCHEMA_SQL)
