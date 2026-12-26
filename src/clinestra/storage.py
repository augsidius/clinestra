"""
Storage: a tiny document store with four backends.

Every record is stored as JSON under a *kind* (``patient``, ``order`` ...),
with its ``site`` and ``patient_id`` lifted out for filtering. Site scoping is
enforced here: every read takes a site, and only library content (cohorts,
protocols and instruments loaded from packs) lives under the shared site
``"*"``.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from typing import Dict, Iterable, List, Optional, Protocol
from urllib.parse import parse_qsl, unquote, urlsplit

__all__ = ["Store", "MemoryStore", "SQLiteStore", "PostgresStore", "MySQLStore", "store_from_url", "redact_url", "LIBRARY_SITE"]

LIBRARY_SITE = "*"


class Store(Protocol):
    def put(self, kind: str, doc: dict) -> None: ...
    def get(self, kind: str, id: str, site: str) -> Optional[dict]: ...
    def list(self, kind: str, site: str, patient_id: Optional[str] = None, /, **where) -> List[dict]: ...
    # Strongly recommended: ``transaction(site, readonly=False)``, a context manager in which every ``put`` is saved
    # together or not at all, and which only one writer per site can be inside at a time, across every process using the
    # database. It must nest (an inner failure undoes only the inner part), and reads inside it must see its own writes.
    # ``readonly=True`` asks for one consistent view and takes no write lock. Without this method the harness can only
    # take turns within its own process, and a crash can leave a record saved without its history.
    #
    # Optional: ``delete(kind, id, site)`` hard-deletes a private (non-clinical) document, e.g. an expired portal
    # session. Clinical records are never hard-deleted; they are soft-deleted through the harness.


def _match(doc: dict, where: dict) -> bool:
    return all(doc.get(k) == v for k, v in where.items() if v is not None)


class MemoryStore:
    """In-process store. Good for tests, notebooks and demos."""

    def __init__(self):
        self._d: Dict[str, Dict[str, dict]] = {}
        self._lock = threading.RLock()
        self._undo: Optional[List[tuple]] = None  # (kind, id, previous document), while a transaction is open

    @contextmanager
    def transaction(self, site: str = "", readonly: bool = False):
        with self._lock:
            outermost = self._undo is None
            if outermost:
                self._undo = []
            mark = len(self._undo)
            try:
                yield
            except BaseException:
                while len(self._undo) > mark:
                    kind, id, old = self._undo.pop()
                    if old is None:
                        self._d[kind].pop(id, None)
                    else:
                        self._d[kind][id] = old
                raise
            finally:
                if outermost:
                    self._undo = None

    def _remember(self, kind, id):
        if self._undo is not None:
            self._undo.append((kind, id, self._d.get(kind, {}).get(id)))

    def put(self, kind, doc):
        with self._lock:
            new = json.loads(json.dumps(doc, default=str))
            self._remember(kind, doc["id"])
            self._d.setdefault(kind, {})[doc["id"]] = new

    def get(self, kind, id, site):
        with self._lock:
            doc = self._d.get(kind, {}).get(id)
        if doc and doc.get("site") in (site, LIBRARY_SITE):
            return json.loads(json.dumps(doc))
        return None

    def site_of(self, kind, id):
        doc = self._d.get(kind, {}).get(id)
        return doc.get("site") if doc else None

    def list(self, kind, site, patient_id=None, /, **where):
        with self._lock:
            docs = list(self._d.get(kind, {}).values())
        out = []
        for doc in docs:  # stored documents are replaced, never changed in place
            if doc.get("site") not in (site, LIBRARY_SITE):
                continue
            if patient_id is not None and doc.get("patient_id") != patient_id:
                continue
            if _match(doc, where):
                out.append(json.loads(json.dumps(doc)))
        return sorted(out, key=lambda d: str(d.get("created_at", "")))

    def delete(self, kind, id, site):
        with self._lock:
            doc = self._d.get(kind, {}).get(id)
            if doc and doc.get("site") == site:
                self._remember(kind, id)
                del self._d[kind][id]


class SQLiteStore:
    """Single-file persistent store using only the standard library."""

    def __init__(self, path: str = "clinestra.db"):
        self.path = path
        # isolation_level=None: each statement commits on its own unless transaction() is open.
        # timeout: how long to wait for another process that is writing.
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
        self._lock = threading.RLock()
        self._depth = 0
        self.migrate()

    @contextmanager
    def transaction(self, site: str = "", readonly: bool = False):
        with self._lock:
            depth = self._depth
            if depth:
                begin, commit = f"SAVEPOINT s{depth}", f"RELEASE s{depth}"
                undo = (f"ROLLBACK TO s{depth}", f"RELEASE s{depth}")
            else:
                # IMMEDIATE takes the write lock now, so what is read inside cannot be stale by the time it is written.
                begin, commit, undo = "BEGIN" if readonly else "BEGIN IMMEDIATE", "COMMIT", ("ROLLBACK",)
            self._conn.execute(begin)
            self._depth += 1
            try:
                yield
                self._conn.execute(commit)
            except BaseException:
                if self._conn.in_transaction:  # SQLite may already have rolled back, e.g. on a full disk
                    for sql in undo:
                        self._conn.execute(sql)
                raise
            finally:
                self._depth = depth

    def ping(self) -> bool:
        with self._lock:
            return self._conn.execute("SELECT 1").fetchone()[0] == 1

    def migrate(self) -> None:
        """Create the schema if it is missing. Safe to run repeatedly."""
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS docs (kind TEXT NOT NULL, id TEXT NOT NULL, site TEXT NOT NULL,"
                " patient_id TEXT, created_at TEXT, data TEXT NOT NULL, PRIMARY KEY (kind, id))")
            self._conn.execute("CREATE INDEX IF NOT EXISTS ix_docs_scope ON docs(kind, site, patient_id)")

    def put(self, kind, doc):
        data = json.dumps(doc, default=str)
        with self._lock:
            self._conn.execute(
                "INSERT INTO docs(kind,id,site,patient_id,created_at,data) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(kind,id) DO UPDATE SET site=excluded.site, patient_id=excluded.patient_id, data=excluded.data",
                (kind, doc["id"], doc["site"], doc.get("patient_id"), str(doc.get("created_at", "")), data))

    def get(self, kind, id, site):
        with self._lock:
            row = self._conn.execute("SELECT data FROM docs WHERE kind=? AND id=? AND site IN (?,?)",
                                     (kind, id, site, LIBRARY_SITE)).fetchone()
        return json.loads(row[0]) if row else None

    def site_of(self, kind, id):
        with self._lock:
            row = self._conn.execute("SELECT site FROM docs WHERE kind=? AND id=?", (kind, id)).fetchone()
        return row[0] if row else None

    def list(self, kind, site, patient_id=None, /, **where):
        sql, args = "SELECT data FROM docs WHERE kind=? AND site IN (?,?)", [kind, site, LIBRARY_SITE]
        if patient_id is not None:
            sql += " AND patient_id=?"
            args.append(patient_id)
        sql += " ORDER BY created_at"
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        docs: Iterable[dict] = (json.loads(r[0]) for r in rows)
        return [d for d in docs if _match(d, where)]

    def delete(self, kind, id, site):
        with self._lock:
            self._conn.execute("DELETE FROM docs WHERE kind=? AND id=? AND site=?", (kind, id, site))


def redact_url(url: str) -> str:
    """The URL with any password removed, safe for logs and error messages."""
    return re.sub(r"(://[^:/@]*):[^@/]*@", r"\1:***@", url)


_NUL = re.compile(r"(?<!\\)(?:\\\\)*\\u0000")
_SCHEMA_LOCK = 72815340  # advisory lock id, so concurrent starts do not race to create the schema


class PostgresStore:
    """PostgreSQL store for multi-process deployments. Needs ``pip install "clinestra[postgres]"``.

    Holds a small thread-safe pool of connections. A write commits on its own unless :meth:`transaction` is open.
    """

    def __init__(self, url: str, pool_size: int = 10):
        try:
            import psycopg
        except ImportError:
            raise ImportError('PostgreSQL needs psycopg. Install it with: pip install "clinestra[postgres]"') from None
        self._psycopg = psycopg
        self._url = url
        self._password = urlsplit(url).password
        self._idle: List = []
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(pool_size)
        self._local = threading.local()  # the connection and locks of this thread's open transaction
        self.migrate()

    def __repr__(self):
        return f"PostgresStore({redact_url(self._url)!r})"

    def _clean(self, exc: Exception) -> str:
        text = str(exc)
        if self._password:
            text = text.replace(self._password, "***")
        return redact_url(text.replace(self._url, redact_url(self._url)))

    def _connect(self):
        try:
            return self._psycopg.connect(self._url, autocommit=True, connect_timeout=10)
        except self._psycopg.Error as exc:
            message = f"Could not connect to PostgreSQL at {redact_url(self._url)}: {self._clean(exc)}"
        raise RuntimeError(message)

    @contextmanager
    def _conn(self, check: bool = False):
        """Borrow a connection. ``check`` first replaces one that was lost while idle."""
        with self._slots:
            with self._lock:
                conn = self._idle.pop() if self._idle else None
            if check and conn is not None:
                try:
                    conn.execute("SELECT 1")
                except self._psycopg.OperationalError:
                    conn.close()
                    self._discard_idle()
            if conn is None or conn.closed:
                conn = self._connect()
            try:
                yield conn
            finally:
                if conn.closed or conn.broken:
                    pass
                else:
                    with self._lock:
                        self._idle.append(conn)

    @contextmanager
    def transaction(self, site: str = "", readonly: bool = False):
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            held = set(self._local.sites)
            try:
                with conn.transaction():  # a savepoint
                    self._lock_site(conn, site, readonly)
                    yield
            except BaseException:
                self._local.sites = held  # undoing a savepoint also releases the locks taken inside it
                raise
            return
        with self._conn(check=True) as conn:
            try:
                with conn.transaction():
                    if readonly:
                        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                    self._local.conn, self._local.sites = conn, set()
                    self._lock_site(conn, site, readonly)
                    yield
            except self._psycopg.OperationalError as exc:
                raise RuntimeError(f"PostgreSQL error: {self._clean(exc)}") from None
            finally:
                self._local.conn = None

    def _lock_site(self, conn, site: str, readonly: bool) -> None:
        """One writer per site at a time, across processes. Released when the outermost transaction ends."""
        if readonly or site in self._local.sites:
            return
        key = int.from_bytes(hashlib.sha256(f"clinestra:{site}".encode()).digest()[:8], "big", signed=True)
        conn.execute("SET LOCAL lock_timeout = '30s'")
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (key,))
        self._local.sites.add(site)

    @staticmethod
    def _fetch(conn, sql, args, fetch):
        cur = conn.execute(sql, args)
        if fetch == "one":
            return cur.fetchone()
        return cur.fetchall() if fetch == "all" else None

    def _run(self, sql: str, args=(), fetch: Optional[str] = None):
        """Run one statement. A connection lost while idle (a server restart, say) is replaced once."""
        if getattr(self._local, "conn", None) is not None:
            return self._fetch(self._local.conn, sql, args, fetch)  # no retry: a lost connection loses the transaction
        for attempt in (1, 2):
            try:
                with self._conn() as conn:
                    return self._fetch(conn, sql, args, fetch)
            except self._psycopg.OperationalError as exc:
                if attempt == 2:
                    raise RuntimeError(f"PostgreSQL error: {self._clean(exc)}") from None
                self._discard_idle()

    def _discard_idle(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, []
        for conn in idle:
            conn.close()

    def ping(self) -> bool:
        return self._run("SELECT 1", fetch="one")[0] == 1

    def migrate(self) -> None:
        """Create the schema if it is missing. Safe to run repeatedly, including from several processes at once."""
        with self._conn() as conn:
            with conn.transaction():
                conn.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK,))
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS docs (kind TEXT NOT NULL, id TEXT NOT NULL, site TEXT NOT NULL,"
                    " patient_id TEXT, created_at TEXT, data JSONB NOT NULL, seq BIGINT GENERATED ALWAYS AS IDENTITY,"
                    " PRIMARY KEY (kind, id))")
                conn.execute("CREATE INDEX IF NOT EXISTS ix_docs_scope ON docs(kind, site, patient_id)")

    def put(self, kind, doc):
        data = json.dumps(doc, default=str)
        if _NUL.search(data):
            raise ValueError("PostgreSQL cannot store NUL characters in text; remove them from this record")
        self._run("INSERT INTO docs(kind,id,site,patient_id,created_at,data) VALUES(%s,%s,%s,%s,%s,%s::jsonb) "
                  "ON CONFLICT(kind,id) DO UPDATE SET site=excluded.site, patient_id=excluded.patient_id, data=excluded.data",
                  (kind, doc["id"], doc["site"], doc.get("patient_id"), str(doc.get("created_at", "")), data))

    def get(self, kind, id, site):
        row = self._run("SELECT data FROM docs WHERE kind=%s AND id=%s AND site IN (%s,%s)",
                        (kind, id, site, LIBRARY_SITE), "one")
        return row[0] if row else None

    def site_of(self, kind, id):
        row = self._run("SELECT site FROM docs WHERE kind=%s AND id=%s", (kind, id), "one")
        return row[0] if row else None

    def list(self, kind, site, patient_id=None, /, **where):
        sql, args = "SELECT data FROM docs WHERE kind=%s AND site IN (%s,%s)", [kind, site, LIBRARY_SITE]
        if patient_id is not None:
            sql += " AND patient_id=%s"
            args.append(patient_id)
        sql += ' ORDER BY created_at COLLATE "C", seq'  # byte order, as in SQLite; seq keeps insertion order for ties
        return [r[0] for r in self._run(sql, args, "all") if _match(r[0], where)]

    def delete(self, kind, id, site):
        self._run("DELETE FROM docs WHERE kind=%s AND id=%s AND site=%s", (kind, id, site))

    def close(self) -> None:
        self._discard_idle()


class MySQLStore:
    """MySQL 8 or MariaDB 10.6+ store for multi-process deployments. Needs ``pip install "clinestra[mysql]"``.

    Ids are compared byte for byte, as in the other stores, so ``A`` and ``a`` are different records. Add
    ``?ssl=true`` to the URL for a verified TLS connection, or ``?ssl_ca=/path/ca.pem`` to use your own authority.
    """

    def __init__(self, url: str, pool_size: int = 10):
        try:
            import pymysql
        except ImportError:
            raise ImportError('MySQL needs PyMySQL. Install it with: pip install "clinestra[mysql]"') from None
        self._driver = pymysql
        self._url = url
        self._options = self._parse(url)
        self._idle: List = []
        self._lock = threading.Lock()
        self._slots = threading.BoundedSemaphore(pool_size)
        self._local = threading.local()  # the connection, locks and depth of this thread's open transaction
        self.migrate()

    def __repr__(self):
        return f"MySQLStore({redact_url(self._url)!r})"

    @staticmethod
    def _parse(url: str) -> dict:
        u = urlsplit(url)
        database = unquote(u.path.lstrip("/"))
        if not u.hostname or not database:
            raise ValueError(f"A MySQL URL looks like mysql://user:password@host:3306/database, not {redact_url(url)}")
        query = dict(parse_qsl(u.query))
        unknown = sorted(set(query) - {"ssl", "ssl_ca"})
        if unknown:
            raise ValueError(f"Unknown MySQL URL options: {', '.join(unknown)}. Supported: ssl, ssl_ca")
        options = {"host": u.hostname, "port": u.port or 3306, "user": unquote(u.username or ""),
                   "password": unquote(u.password or ""), "database": database, "charset": "utf8mb4",
                   "autocommit": True, "connect_timeout": 10}
        if query.get("ssl_ca") or query.get("ssl", "").lower() in ("1", "true", "yes"):
            import ssl
            options["ssl"] = ssl.create_default_context(cafile=query.get("ssl_ca"))
        return options

    def _clean(self, exc: Exception) -> str:
        text = str(exc)
        if self._options["password"]:
            text = text.replace(self._options["password"], "***")
        return redact_url(text)

    def _lost(self):
        return (self._driver.err.OperationalError, self._driver.err.InterfaceError)

    def _connect(self):
        try:
            conn = self._driver.connect(**self._options)
            # Strict, so a value that does not fit is refused rather than cut short.
            self._fetch(conn, "SET SESSION sql_mode='STRICT_ALL_TABLES,NO_ENGINE_SUBSTITUTION'")
            # Each statement sees what other processes have committed; the locks below keep writers apart.
            self._fetch(conn, "SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
            return conn
        except (self._driver.err.Error, RuntimeError) as exc:
            message = f"Could not connect to MySQL at {redact_url(self._url)}: {self._clean(exc)}"
        raise RuntimeError(message)

    @contextmanager
    def _conn(self, check: bool = False):
        """Borrow a connection. ``check`` first replaces one that was lost while idle."""
        with self._slots:
            with self._lock:
                conn = self._idle.pop() if self._idle else None
            if check and conn is not None:
                try:
                    conn.ping(reconnect=False)
                except self._driver.err.Error:
                    self._drop(conn)
                    self._discard_idle()
                    conn = None
            if conn is None or not conn.open:
                conn = self._connect()
            try:
                yield conn
            finally:
                if conn.open:
                    with self._lock:
                        self._idle.append(conn)

    @staticmethod
    def _drop(conn) -> None:
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - already closed by the server
            pass

    @contextmanager
    def transaction(self, site: str = "", readonly: bool = False):
        local = self._local
        conn = getattr(local, "conn", None)
        if conn is not None:
            if not readonly:
                self._lock_name(conn, self._site_lock(site), local.names)
            local.depth += 1
            name = f"s{local.depth}"
            self._fetch(conn, f"SAVEPOINT {name}")
            try:
                yield
                self._fetch(conn, f"RELEASE SAVEPOINT {name}")
            except BaseException:
                if conn.open:
                    try:
                        self._fetch(conn, f"ROLLBACK TO SAVEPOINT {name}")
                    except self._driver.err.Error:  # the server already undid everything, e.g. after a deadlock
                        pass
                raise
            finally:
                local.depth -= 1
            return
        with self._conn(check=True) as conn:
            names: List[str] = []
            try:
                if readonly:
                    self._fetch(conn, "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                    self._fetch(conn, "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
                else:
                    self._lock_name(conn, self._site_lock(site), names)
                    self._fetch(conn, "START TRANSACTION")
                local.conn, local.names, local.depth = conn, names, 0
                yield
                conn.commit()
            except BaseException as exc:
                try:
                    conn.rollback()
                except Exception:  # noqa: BLE001 - a lost connection is rolled back by the server
                    self._drop(conn)
                if isinstance(exc, self._lost()):
                    raise RuntimeError(f"MySQL error: {self._clean(exc)}") from None
                raise
            finally:
                local.conn = None
                self._unlock(conn, names)

    def _site_lock(self, site: str) -> str:
        """Lock names are shared by the whole server, so the database name is part of it. At most 64 characters."""
        return "clinestra:" + hashlib.sha256(f"{self._options['database']}:{site}".encode()).hexdigest()[:40]

    def _lock_name(self, conn, name: str, held: List[str]) -> None:
        """One writer per site at a time, across processes. Held until the outermost transaction has ended."""
        if name in held:
            return
        if self._fetch(conn, "SELECT GET_LOCK(%s, 30)", (name,), "one")[0] != 1:
            raise RuntimeError("MySQL error: another process held the write lock for 30 seconds")
        held.append(name)

    def _unlock(self, conn, names: List[str]) -> None:
        try:
            for name in names:
                if conn.open:
                    self._fetch(conn, "SELECT RELEASE_LOCK(%s)", (name,), "one")
        except Exception:  # noqa: BLE001 - closing the connection releases its locks
            self._drop(conn)

    @staticmethod
    def _fetch(conn, sql, args=(), fetch=None):
        with conn.cursor() as cur:
            cur.execute(sql, args or None)
            if fetch == "one":
                return cur.fetchone()
            return cur.fetchall() if fetch == "all" else None

    def _run(self, sql: str, args=(), fetch: Optional[str] = None):
        """Run one statement. A connection lost while idle (a server restart, say) is replaced once."""
        if getattr(self._local, "conn", None) is not None:
            return self._fetch(self._local.conn, sql, args, fetch)  # no retry: a lost connection loses the transaction
        for attempt in (1, 2):
            try:
                with self._conn() as conn:
                    return self._fetch(conn, sql, args, fetch)
            except self._lost() as exc:
                if attempt == 2:
                    raise RuntimeError(f"MySQL error: {self._clean(exc)}") from None
                self._discard_idle()

    def _discard_idle(self) -> None:
        with self._lock:
            idle, self._idle = self._idle, []
        for conn in idle:
            self._drop(conn)

    def ping(self) -> bool:
        return self._run("SELECT 1", fetch="one")[0] == 1

    def migrate(self) -> None:
        """Create the schema if it is missing. Safe to run repeatedly, including from several processes at once."""
        # VARBINARY compares exact bytes. ``data`` is text, not JSON, because MySQL's JSON type rewrites numbers.
        with self._conn() as conn:
            names: List[str] = []
            try:
                self._lock_name(conn, self._site_lock("schema"), names)
                if self._fetch(conn, "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema=DATABASE()"
                                     " AND table_name='docs'", (), "one")[0]:
                    return
                self._fetch(conn,
                            "CREATE TABLE docs (kind VARBINARY(128) NOT NULL, id VARBINARY(255) NOT NULL,"
                            " site VARBINARY(255) NOT NULL, patient_id VARBINARY(255), created_at VARBINARY(64),"
                            " data LONGTEXT CHARACTER SET utf8mb4 NOT NULL, seq BIGINT NOT NULL AUTO_INCREMENT,"
                            " PRIMARY KEY (kind, id), UNIQUE KEY ix_docs_seq (seq),"
                            " KEY ix_docs_scope (kind, site, patient_id)) ENGINE=InnoDB")
            finally:
                self._unlock(conn, names)

    def put(self, kind, doc):
        self._run("INSERT INTO docs(kind,id,site,patient_id,created_at,data) VALUES(%s,%s,%s,%s,%s,%s) "
                  "ON DUPLICATE KEY UPDATE site=VALUES(site), patient_id=VALUES(patient_id), data=VALUES(data)",
                  (*self._b(kind, doc["id"], doc["site"], doc.get("patient_id"), str(doc.get("created_at", ""))),
                   json.dumps(doc, default=str)))

    @staticmethod
    def _b(*values):
        return tuple(None if v is None else str(v).encode() for v in values)

    def get(self, kind, id, site):
        row = self._run("SELECT data FROM docs WHERE kind=%s AND id=%s AND site IN (%s,%s)",
                        self._b(kind, id, site, LIBRARY_SITE), "one")
        return json.loads(row[0]) if row else None

    def site_of(self, kind, id):
        row = self._run("SELECT site FROM docs WHERE kind=%s AND id=%s", self._b(kind, id), "one")
        return row[0].decode() if row else None

    def list(self, kind, site, patient_id=None, /, **where):
        sql, args = "SELECT data, created_at, seq FROM docs WHERE kind=%s AND site IN (%s,%s)", [kind, site, LIBRARY_SITE]
        if patient_id is not None:
            sql += " AND patient_id=%s"
            args.append(patient_id)
        # Sorted here: MySQL can run out of sort memory on long documents.
        rows = sorted(self._run(sql, self._b(*args), "all"), key=lambda r: (r[1] or b"", r[2]))
        return [d for d in (json.loads(r[0]) for r in rows) if _match(d, where)]

    def delete(self, kind, id, site):
        self._run("DELETE FROM docs WHERE kind=%s AND id=%s AND site=%s", self._b(kind, id, site))

    def counts(self) -> Dict[str, int]:
        return {k.decode(): n for k, n in self._run("SELECT kind, COUNT(*) FROM docs GROUP BY kind ORDER BY kind", fetch="all")}

    def rows(self) -> List[tuple]:
        """Every stored record as (kind, document), in the order it was written."""
        return [(k.decode(), json.loads(d)) for k, d in self._run("SELECT kind, data FROM docs ORDER BY seq", fetch="all")]

    def close(self) -> None:
        self._discard_idle()


def store_from_url(url: Optional[str]) -> "Store":
    """``postgresql://`` or ``postgres://`` gives PostgreSQL, ``mysql://`` or ``mariadb://`` gives MySQL,
    ``sqlite:///path`` or a plain path gives SQLite, ``None`` gives memory."""
    if not url:
        return MemoryStore()
    if url.startswith(("postgresql://", "postgres://")):
        return PostgresStore(url)
    if url.startswith(("mysql://", "mysql+pymysql://", "mariadb://")):
        return MySQLStore(url)
    if url.startswith("sqlite:///"):
        path = url[len("sqlite:///"):]
        return SQLiteStore(path or ":memory:")
    if "://" in url:
        raise ValueError(f"Unsupported database URL {redact_url(url)}. Use postgresql://..., mysql://... or sqlite:///path")
    return SQLiteStore(url)
