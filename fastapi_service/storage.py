import json
import logging
import math
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import get_db_path

logger = logging.getLogger(__name__)

CACHE_NAMESPACE_PREFIX = "v3:"
DEFAULT_MAX_CACHE_ENTRIES = 2000
SWEEP_INTERVAL_SECONDS = 60.0
SWEEP_WRITE_CADENCE = 50

_DB_LOCK = threading.RLock()
_CONNECTIONS: Dict[Tuple[int, str], sqlite3.Connection] = {}
_PATH_LOCKS: Dict[str, threading.RLock] = {}
_INITIALIZED_PATHS: set[str] = set()

# Periodic expiry sweep state keyed by (db_key, table_name): [last_sweep_mono, writes_since_sweep]
_SWEEP_LOCK = threading.Lock()
_SWEEP_STATE: Dict[Tuple[str, str], List[float]] = {}

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);

CREATE TABLE IF NOT EXISTS rate_limits (
    bucket_key TEXT NOT NULL,
    window_start INTEGER NOT NULL,
    count INTEGER NOT NULL,
    expires_at REAL NOT NULL,
    PRIMARY KEY (bucket_key, window_start)
);
CREATE INDEX IF NOT EXISTS idx_rate_limits_expires ON rate_limits(expires_at);

CREATE TABLE IF NOT EXISTS report_citations (
    report_id TEXT PRIMARY KEY,
    urls_json TEXT NOT NULL,
    citations_json TEXT NOT NULL,
    context_summary TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_report_citations_expires ON report_citations(expires_at);

CREATE TABLE IF NOT EXISTS cache_entries (
    namespace TEXT NOT NULL,
    cache_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    PRIMARY KEY (namespace, cache_key)
);
CREATE INDEX IF NOT EXISTS idx_cache_entries_expires ON cache_entries(expires_at);
"""


def versioned_cache_namespace(namespace: str) -> str:
    """Prefix cache namespaces with `v3:` to isolate current entries from legacy cache rows."""
    cleaned = (namespace or "").strip()
    if cleaned.startswith(CACHE_NAMESPACE_PREFIX):
        return cleaned
    return f"{CACHE_NAMESPACE_PREFIX}{cleaned}"


def get_max_cache_entries() -> int:
    """Return the maximum number of rows permitted in `cache_entries`."""
    raw = os.getenv("PROPHECY_MAX_CACHE_ENTRIES")
    if raw is not None and raw.strip():
        try:
            val = int(raw.strip())
            if val > 0:
                return val
        except ValueError:
            pass
    return DEFAULT_MAX_CACHE_ENTRIES


def _resolved_db_key() -> Tuple[str, Optional[Path]]:
    raw = get_db_path()
    if raw == ":memory:":
        return (":memory:", None)
    path = Path(raw).expanduser().resolve()
    return (str(path), path)


def _get_path_lock(db_key: str) -> threading.RLock:
    with _DB_LOCK:
        lock = _PATH_LOCKS.get(db_key)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[db_key] = lock
        return lock


def _init_connection(conn: sqlite3.Connection, is_memory: bool) -> None:
    if not is_memory:
        conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.executescript(_SCHEMA_SQL)


def get_db_connection() -> Tuple[sqlite3.Connection, threading.RLock]:
    """
    Return a thread-scoped SQLite WAL connection and per-DB RLock keyed dynamically
    by the resolved Path(get_db_path()).
    """
    db_key, db_path = _resolved_db_key()
    path_lock = _get_path_lock(db_key)
    tid = threading.get_ident()
    conn_key = (tid, db_key)

    with _DB_LOCK:
        conn = _CONNECTIONS.get(conn_key)
        if conn is not None:
            if db_path is not None and not db_path.exists():
                try:
                    conn.close()
                except Exception:
                    pass
                _CONNECTIONS.pop(conn_key, None)
                _INITIALIZED_PATHS.discard(db_key)
                conn = None
        if conn is None:
            if db_path is not None:
                db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                db_key,
                timeout=5.0,
                isolation_level=None,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            _CONNECTIONS[conn_key] = conn

        needs_init = db_key not in _INITIALIZED_PATHS
        if needs_init:
            with path_lock:
                _init_connection(conn, is_memory=(db_path is None))
                _INITIALIZED_PATHS.add(db_key)

        return conn, path_lock


def close_all_db_connections() -> None:
    """Close all open SQLite connections across threads and reset initialization/sweep caches."""
    with _DB_LOCK:
        for conn in list(_CONNECTIONS.values()):
            try:
                conn.close()
            except Exception:
                pass
        _CONNECTIONS.clear()
        _INITIALIZED_PATHS.clear()
    with _SWEEP_LOCK:
        _SWEEP_STATE.clear()


def check_db_health() -> bool:
    """Verify SQLite WAL initialization and read/query connectivity."""
    try:
        conn, path_lock = get_db_connection()
        with path_lock:
            row = conn.execute("SELECT 1").fetchone()
            return bool(row and row[0] == 1)
    except Exception as exc:
        logger.warning("SQLite health check failed: %s", exc)
        return False


def _run_write(conn: sqlite3.Connection, lock: threading.RLock, fn) -> Any:
    with lock:
        conn.execute("BEGIN IMMEDIATE")
        try:
            result = fn(conn)
            conn.execute("COMMIT")
            return result
        except Exception:
            try:
                conn.execute("ROLLBACK")
            except Exception:
                pass
            raise


def _should_run_periodic_sweep(table_name: str) -> bool:
    """
    Determine whether an expiry sweep should run for `table_name` on the current DB.
    Sweeps periodically (every SWEEP_INTERVAL_SECONDS or every SWEEP_WRITE_CADENCE writes)
    instead of scanning expired rows on every write.
    """
    db_key, _ = _resolved_db_key()
    key = (db_key, table_name)
    now_mono = time.monotonic()
    with _SWEEP_LOCK:
        entry = _SWEEP_STATE.get(key)
        if entry is None:
            # First write records baseline without forcing an unnecessary sweep immediately
            _SWEEP_STATE[key] = [now_mono, 1.0]
            return False
        last_sweep, writes = entry[0], entry[1] + 1.0
        if (now_mono - last_sweep) >= SWEEP_INTERVAL_SECONDS or writes >= SWEEP_WRITE_CADENCE:
            entry[0] = now_mono
            entry[1] = 0.0
            return True
        entry[1] = writes
        return False


def sweep_expired_entries() -> Dict[str, int]:
    """Explicitly purge expired rows across all SQLite tables and return deleted counts."""
    conn, lock = get_db_connection()
    now = time.time()

    def _op(c: sqlite3.Connection) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for tbl in ("cache_entries", "sessions", "rate_limits", "report_citations"):
            cur = c.execute(f"DELETE FROM {tbl} WHERE expires_at <= ?", (now,))
            counts[tbl] = int(cur.rowcount or 0)
        return counts

    return _run_write(conn, lock, _op)


# ---- Persistent Cache Helpers (v3 namespaced + row-capped) ----


def cache_get(namespace: str, cache_key: str) -> Optional[Any]:
    """Retrieve a non-expired JSON payload from SQLite cache_entries (v3 namespace), or None."""
    ns = versioned_cache_namespace(namespace)
    conn, lock = get_db_connection()
    now = time.time()
    with lock:
        row = conn.execute(
            "SELECT payload_json, expires_at FROM cache_entries WHERE namespace = ? AND cache_key = ?",
            (ns, cache_key),
        ).fetchone()
        if row is None:
            return None
        if float(row["expires_at"]) <= now:
            def _delete_expired(c: sqlite3.Connection) -> None:
                c.execute(
                    "DELETE FROM cache_entries WHERE namespace = ? AND cache_key = ?",
                    (ns, cache_key),
                )
            _run_write(conn, lock, _delete_expired)
            return None
        try:
            return json.loads(row["payload_json"])
        except Exception:
            return None


def cache_set(
    namespace: str,
    cache_key: str,
    payload: Any,
    ttl_seconds: int = 600,
    *,
    max_entries: Optional[int] = None,
) -> None:
    """
    Persist a JSON-serializable payload into SQLite cache_entries under a `v3:` namespace.
    Runs expiry sweeps periodically (not on every write) and caps total rows to `max_entries`.
    """
    ns = versioned_cache_namespace(namespace)
    serialized = json.dumps(payload, ensure_ascii=False)
    conn, lock = get_db_connection()
    now = time.time()
    expires_at = now + max(1, int(ttl_seconds))
    cap = max(1, int(max_entries)) if max_entries is not None else get_max_cache_entries()
    do_sweep = _should_run_periodic_sweep("cache_entries")

    def _op(c: sqlite3.Connection) -> None:
        if do_sweep:
            c.execute("DELETE FROM cache_entries WHERE expires_at <= ?", (now,))
        c.execute(
            """
            INSERT OR REPLACE INTO cache_entries (namespace, cache_key, payload_json, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (ns, cache_key, serialized, now, expires_at),
        )
        count_row = c.execute("SELECT COUNT(*) AS cnt FROM cache_entries").fetchone()
        total_rows = int(count_row["cnt"]) if count_row else 0
        if total_rows > cap:
            # First drop any expired rows if we haven't swept yet, then evict oldest rows.
            if not do_sweep:
                c.execute("DELETE FROM cache_entries WHERE expires_at <= ?", (now,))
                count_row = c.execute("SELECT COUNT(*) AS cnt FROM cache_entries").fetchone()
                total_rows = int(count_row["cnt"]) if count_row else 0
            overflow = total_rows - cap
            if overflow > 0:
                c.execute(
                    """
                    DELETE FROM cache_entries
                    WHERE rowid IN (
                        SELECT rowid FROM cache_entries
                        ORDER BY expires_at ASC, created_at ASC
                        LIMIT ?
                    )
                    """,
                    (overflow,),
                )

    _run_write(conn, lock, _op)


def cache_delete(
    namespace: Optional[str] = None,
    cache_key: Optional[str] = None,
) -> int:
    """Delete matching cache entries (single key, whole v3 namespace, or entire cache)."""
    conn, lock = get_db_connection()

    def _op(c: sqlite3.Connection) -> int:
        if namespace is not None and cache_key is not None:
            ns = versioned_cache_namespace(namespace)
            cur = c.execute(
                "DELETE FROM cache_entries WHERE namespace = ? AND cache_key = ?",
                (ns, cache_key),
            )
        elif namespace is not None:
            ns = versioned_cache_namespace(namespace)
            cur = c.execute(
                "DELETE FROM cache_entries WHERE namespace = ?",
                (ns,),
            )
        else:
            cur = c.execute("DELETE FROM cache_entries")
        return int(cur.rowcount or 0)

    return _run_write(conn, lock, _op)


# ---- Persistent Session Helpers ----


def session_create(token_hash: str, ttl_seconds: int = 86400) -> float:
    """Store a hashed session token with expiration timestamp; returns expires_at."""
    conn, lock = get_db_connection()
    now = time.time()
    expires_at = now + max(1, int(ttl_seconds))
    do_sweep = _should_run_periodic_sweep("sessions")

    def _op(c: sqlite3.Connection) -> None:
        if do_sweep:
            c.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        c.execute(
            """
            INSERT OR REPLACE INTO sessions (token_hash, created_at, expires_at)
            VALUES (?, ?, ?)
            """,
            (token_hash, now, expires_at),
        )

    _run_write(conn, lock, _op)
    return expires_at


def session_validate(token_hash: str) -> bool:
    """Return True if token_hash exists in SQLite sessions and has not expired."""
    if not token_hash:
        return False
    conn, lock = get_db_connection()
    now = time.time()
    with lock:
        row = conn.execute(
            "SELECT expires_at FROM sessions WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if row is None:
            return False
        if float(row["expires_at"]) <= now:
            def _del(c: sqlite3.Connection) -> None:
                c.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            _run_write(conn, lock, _del)
            return False
        return True


def session_delete(token_hash: str) -> bool:
    """Invalidate a session by token_hash; returns True if a row was removed."""
    if not token_hash:
        return False
    conn, lock = get_db_connection()

    def _op(c: sqlite3.Connection) -> bool:
        cur = c.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
        return bool(cur.rowcount and cur.rowcount > 0)

    return _run_write(conn, lock, _op)


# ---- Persistent Rate Limit Helpers ----


def rate_limit_hit(
    bucket_key: str,
    limit: int,
    window_seconds: int = 60,
) -> Tuple[bool, int, int]:
    """
    Atomically increment a fixed-window rate-limit counter in SQLite.
    Returns (allowed, remaining, retry_after_sec).
    """
    conn, lock = get_db_connection()
    now = time.time()
    window = max(1, int(window_seconds))
    lim = max(1, int(limit))
    window_start = int(now // window) * window
    window_end = window_start + window
    expires_at = float(window_end)
    retry_after = max(1, int(math.ceil(window_end - now)))
    do_sweep = _should_run_periodic_sweep("rate_limits")

    def _op(c: sqlite3.Connection) -> Tuple[bool, int, int]:
        if do_sweep:
            c.execute("DELETE FROM rate_limits WHERE expires_at <= ?", (now,))
        c.execute(
            """
            INSERT INTO rate_limits (bucket_key, window_start, count, expires_at)
            VALUES (?, ?, 1, ?)
            ON CONFLICT(bucket_key, window_start)
            DO UPDATE SET count = count + 1, expires_at = excluded.expires_at
            """,
            (bucket_key, window_start, expires_at),
        )
        row = c.execute(
            "SELECT count FROM rate_limits WHERE bucket_key = ? AND window_start = ?",
            (bucket_key, window_start),
        ).fetchone()
        count = int(row["count"]) if row else 1
        if count <= lim:
            return (True, max(0, lim - count), 0)
        return (False, 0, retry_after)

    return _run_write(conn, lock, _op)


def clear_rate_limits() -> int:
    """Clear all rows from rate_limits table."""
    conn, lock = get_db_connection()

    def _op(c: sqlite3.Connection) -> int:
        cur = c.execute("DELETE FROM rate_limits")
        return int(cur.rowcount or 0)

    return _run_write(conn, lock, _op)


# ---- Persistent Report Citation Registry Helpers ----


def report_citations_get(report_id: str) -> Optional[Dict[str, Any]]:
    """Fetch a non-expired report_citations record from SQLite, or None."""
    if not report_id:
        return None
    conn, lock = get_db_connection()
    now = time.time()
    with lock:
        row = conn.execute(
            """
            SELECT report_id, urls_json, citations_json, context_summary, created_at, expires_at
            FROM report_citations
            WHERE report_id = ?
            """,
            (report_id,),
        ).fetchone()
        if row is None:
            return None
        if float(row["expires_at"]) <= now:
            def _del(c: sqlite3.Connection) -> None:
                c.execute("DELETE FROM report_citations WHERE report_id = ?", (report_id,))
            _run_write(conn, lock, _del)
            return None
        try:
            urls = json.loads(row["urls_json"])
        except Exception:
            urls = []
        try:
            citations = json.loads(row["citations_json"])
        except Exception:
            citations = []
        return {
            "report_id": row["report_id"],
            "urls": urls if isinstance(urls, list) else [],
            "citations": citations if isinstance(citations, list) else [],
            "context_summary": row["context_summary"] or "",
            "created_at": float(row["created_at"]),
            "expires_at": float(row["expires_at"]),
        }


def report_citations_upsert(
    report_id: str,
    urls: List[str],
    citations: List[Dict[str, Any]],
    context_summary: str,
    ttl_seconds: int = 7 * 86400,
) -> None:
    """Persist or update a report_citations record in SQLite."""
    conn, lock = get_db_connection()
    now = time.time()
    expires_at = now + max(1, int(ttl_seconds))
    urls_json = json.dumps(urls, ensure_ascii=False)
    citations_json = json.dumps(citations, ensure_ascii=False)
    summary = context_summary or ""
    do_sweep = _should_run_periodic_sweep("report_citations")

    def _op(c: sqlite3.Connection) -> None:
        if do_sweep:
            c.execute("DELETE FROM report_citations WHERE expires_at <= ?", (now,))
        c.execute(
            """
            INSERT OR REPLACE INTO report_citations
                (report_id, urls_json, citations_json, context_summary, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (report_id, urls_json, citations_json, summary, now, expires_at),
        )

    _run_write(conn, lock, _op)


def report_citations_clear() -> int:
    """Clear all dynamically registered rows from report_citations."""
    conn, lock = get_db_connection()

    def _op(c: sqlite3.Connection) -> int:
        cur = c.execute("DELETE FROM report_citations")
        return int(cur.rowcount or 0)

    return _run_write(conn, lock, _op)
