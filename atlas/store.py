"""Project data in one SQLite file per project: data/<project>/atlas.db.

Before, every chat message rewrote the whole studio.json (chat + suite + last run, hundreds of KB) and every bug change
rewrote bugs.json. Now each kind of thing is its own table and only what changed is written, inside a transaction, so:
- a crash in the middle of a write cannot leave a half-written file (SQLite rolls the change back);
- a long chat or many runs do not make every save slower;
- several threads (the run, the chat, the page) can read and write safely.

Tables
  state  one row: the project's studio state without the chat
  msgs   one row per chat message (n = its number)
  bugs   one row per bug, in the order they were found
  runs   one row per test run
  cache  answers worth reusing (the AI judge's verdict on an unchanged answer)

The old JSON files are read once, copied in, and renamed to *.imported (kept as a backup, never read again).
`backup_all()` copies every project database to data/_backups/<date>/ with SQLite's own safe copy.
"""
import contextlib
import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path

import core

SCHEMA = """
CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, body TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS msgs  (n INTEGER PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS bugs  (id TEXT PRIMARY KEY, pos INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs  (id TEXT PRIMARY KEY, started INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, body TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta  (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

_LOCK = threading.RLock()
_DB = {}            # str(path) -> sqlite3.Connection (one per project, shared by threads under _LOCK)
_SEEN = {}          # (str(path), table) -> {row id: hash of what is stored}, so unchanged rows are not written again


def _dump(obj):
    return core.whole_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))          # half an emoji in one message must not stop every later save


def _hash(text):
    return hashlib.blake2b(text.encode("utf-8"), digest_size=16).hexdigest()


def _connect(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=30, check_same_thread=False, isolation_level=None)
    try:
        con.execute("PRAGMA journal_mode=WAL")           # readers never wait for a writer
        con.execute("PRAGMA synchronous=NORMAL")
        con.execute("PRAGMA busy_timeout=30000")
        con.executescript(SCHEMA)
    except BaseException:                                # a damaged file: do not keep it open
        con.close()
        raise
    return con


def db(cdir):
    """The open database of the project folder `cdir` (created, and old JSON copied in, on first use)."""
    cdir = Path(cdir)
    key = str(cdir / "atlas.db")
    with _LOCK:
        con = _DB.get(key)
        if con is None:
            con = _connect(cdir / "atlas.db")
            try:
                _import_json(cdir, con)
            except BaseException:                        # not kept: the next use tries the import again instead of running on an empty project
                con.close()
                raise
            _DB[key] = con
        return con


def close(cdir):
    """Forget the project's connection (the project is being deleted)."""
    key = str(Path(cdir) / "atlas.db")
    with _LOCK:
        con = _DB.pop(key, None)
        for k in [k for k in _SEEN if k[0] == key]:
            _SEEN.pop(k, None)
        if con is not None:
            con.close()


class _tx:
    """BEGIN IMMEDIATE ... COMMIT, rolled back on any error."""
    def __init__(self, con):
        self.con = con

    def __enter__(self):
        _LOCK.acquire()
        try:
            self.con.execute("BEGIN IMMEDIATE")
        except BaseException:                    # "database is locked": the lock is shared by every project, so it must be given back
            _LOCK.release()
            raise
        return self.con

    def __exit__(self, kind, *_):
        try:
            if not kind:
                self.con.execute("COMMIT")
        finally:
            try:
                if self.con.in_transaction:      # an error, or a commit that failed: left open, every later save of this project would fail
                    self.con.execute("ROLLBACK")
            finally:
                _LOCK.release()
        return False


# ------------------------------------------------------------------ the old JSON files, once
DAMAGED = object()


def _read(path):
    """The JSON in `path`; None when there is no such file, DAMAGED when it cannot be understood. A file another program is holding (antivirus, OneDrive) is tried again and then
    raised: nothing is imported, and the next use of the project tries again."""
    for i in range(5):
        try:
            return json.loads(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return None
        except ValueError:
            return DAMAGED
        except OSError:
            if i == 4:
                raise
            time.sleep(0.15 * (i + 1))


def _retire(path):
    try:
        path.replace(path.with_name(path.name + ".imported"))
    except OSError:
        pass


def _set_aside(path):
    """Keep a damaged file under a name that says so. Returns that name."""
    new = path.with_name(path.name + ".damaged")
    if new.exists():
        new = path.with_name(f"{path.name}.{int(time.time())}.damaged")
    try:
        path.replace(new)
    except OSError:
        return path.name
    return new.name


def _import_json(cdir, con):
    if con.execute("SELECT 1 FROM meta WHERE name='imported'").fetchone():
        return
    damaged = []

    def read(f, kind):
        v = _read(f)
        if v is DAMAGED or (v is not None and not isinstance(v, kind)):
            damaged.append(f)
            return None
        return v
    with _tx(con):
        s = read(cdir / "studio.json", dict)
        if s is not None:
            msgs = s.pop("msgs", []) or []
            con.execute("INSERT OR REPLACE INTO state VALUES ('studio', ?, ?)", (_dump(s), int(time.time())))
            con.executemany("INSERT OR REPLACE INTO msgs VALUES (?, ?)", [(i, _dump({**m, "n": i})) for i, m in enumerate(msgs)])
        b = read(cdir / "bugs.json", list)
        if b is not None:
            con.executemany("INSERT OR REPLACE INTO bugs VALUES (?, ?, ?)", [(x["id"], i, _dump(x)) for i, x in enumerate(b) if isinstance(x, dict) and x.get("id")])
        rdir = cdir / "studio_runs"
        files = sorted(rdir.glob("*.json")) if rdir.exists() else []
        runs = [r for r in (read(f, dict) for f in files) if r and r.get("id")]
        con.executemany("INSERT OR REPLACE INTO runs VALUES (?, ?, ?)", [(r["id"], int(r.get("started") or 0), _dump(r)) for r in runs])
        if damaged:                                                    # never silently empty: the tester is told, and the file stays
            kept = [_set_aside(f) for f in damaged]
            n = con.execute("SELECT COALESCE(MAX(n) + 1, 0) FROM msgs").fetchone()[0]
            text = (f"I could not read {', '.join(f.name for f in damaged)} of this project: the file is damaged, so nothing was loaded from it. "
                    f"It was not thrown away: it is kept as {', '.join(kept)} in {cdir}.")
            con.execute("INSERT INTO msgs VALUES (?, ?)", (n, _dump({"n": n, "who": "atlas", "kind": "text", "text": text, "ts": int(time.time())})))
            core.log_problem("store.import", text, project=cdir.name)
        con.execute("INSERT OR REPLACE INTO meta VALUES ('imported', ?)", (str(int(time.time())),))
    for f in (cdir / "studio.json", cdir / "bugs.json", *files):
        if f.exists() and f not in damaged:
            _retire(f)


# ------------------------------------------------------------------ studio state + chat
def load_state(cdir):
    """The studio state with its chat in s['msgs'], or None for a new project."""
    con = db(cdir)
    key = str(Path(cdir) / "atlas.db")
    with _LOCK:
        row = con.execute("SELECT body FROM state WHERE name='studio'").fetchone()
        rows = con.execute("SELECT n, body FROM msgs ORDER BY n").fetchall()
        if row is None and not rows:
            return None
        s = json.loads(row[0]) if row else {}
        s["msgs"] = [json.loads(b) for _n, b in rows]
        _SEEN[(key, "msgs")] = {n: _hash(b) for n, b in rows}
        _SEEN[(key, "state")] = {"studio": _hash(row[0]) if row else ""}
        return s


def save_state(cdir, s):
    """Write what changed: the state row if it changed, and only the chat messages that are new or changed."""
    con = db(cdir)
    key = str(Path(cdir) / "atlas.db")
    msgs = s.get("msgs") or []
    rest = _dump({k: v for k, v in s.items() if k != "msgs"})
    with _LOCK:
        seen_m = _SEEN.setdefault((key, "msgs"), {})
        seen_s = _SEEN.setdefault((key, "state"), {})
        todo = []
        for i, m in enumerate(msgs):
            body = _dump(m)
            h = _hash(body)
            if seen_m.get(i) != h:
                todo.append((i, body, h))
        gone = [n for n in seen_m if n >= len(msgs)]
        rest_h = _hash(rest)
        if not todo and not gone and seen_s.get("studio") == rest_h:
            return
        with _tx(con):
            if seen_s.get("studio") != rest_h:
                con.execute("INSERT OR REPLACE INTO state VALUES ('studio', ?, ?)", (rest, int(time.time())))
            con.executemany("INSERT OR REPLACE INTO msgs VALUES (?, ?)", [(i, b) for i, b, _h in todo])
            if gone:
                con.execute("DELETE FROM msgs WHERE n >= ?", (len(msgs),))
        seen_s["studio"] = rest_h
        for i, _b, h in todo:
            seen_m[i] = h
        for n in gone:
            seen_m.pop(n, None)


# ------------------------------------------------------------------ bugs
def bugs(cdir):
    con = db(cdir)
    key = str(Path(cdir) / "atlas.db")
    with _LOCK:
        rows = con.execute("SELECT id, pos, body FROM bugs ORDER BY pos").fetchall()
        _SEEN[(key, "bugs")] = {i: _hash(b + f"#{p}") for i, p, b in rows}
        return [json.loads(b) for _i, _p, b in rows]


def save_bugs(cdir, items):
    """The whole bug list as it should be: new and changed bugs are written, removed ones deleted, the rest left alone."""
    con = db(cdir)
    key = str(Path(cdir) / "atlas.db")
    with _LOCK:
        seen = _SEEN.get((key, "bugs"))
        if seen is None:
            seen = {i: _hash(b + f"#{p}") for i, p, b in con.execute("SELECT id, pos, body FROM bugs").fetchall()}
        rows, now = [], {}
        for pos, b in enumerate(items):
            body = _dump(b)
            h = _hash(body + f"#{pos}")
            now[b["id"]] = h
            if seen.get(b["id"]) != h:
                rows.append((b["id"], pos, body))
        gone = [i for i in seen if i not in now]
        if rows or gone:
            with _tx(con):
                con.executemany("INSERT OR REPLACE INTO bugs VALUES (?, ?, ?)", rows)
                con.executemany("DELETE FROM bugs WHERE id = ?", [(i,) for i in gone])
        _SEEN[(key, "bugs")] = now


# ------------------------------------------------------------------ runs
def save_run(cdir, run):
    con = db(cdir)
    with _tx(con):
        con.execute("INSERT OR REPLACE INTO runs VALUES (?, ?, ?)", (run["id"], int(run.get("started") or 0), _dump(run)))


def run(cdir, rid):
    con = db(cdir)
    with _LOCK:
        row = con.execute("SELECT body FROM runs WHERE id = ?", (rid,)).fetchone()
    return json.loads(row[0]) if row else None


def runs(cdir, newest_first=False):
    con = db(cdir)
    with _LOCK:
        rows = con.execute("SELECT body FROM runs ORDER BY started " + ("DESC" if newest_first else "ASC")).fetchall()
    return [json.loads(b) for (b,) in rows]


def runs_newest(cdir, page=20):
    """Runs newest first, read a page at a time, so a caller that only needs the latest ones can stop early."""
    con = db(cdir)
    at = 0
    while True:
        with _LOCK:
            rows = con.execute("SELECT body FROM runs ORDER BY started DESC LIMIT ? OFFSET ?", (page, at)).fetchall()
        for (b,) in rows:
            yield json.loads(b)
        if len(rows) < page:
            return
        at += page


def runs_where_state(cdir, states):
    """Runs whose state is one of `states` (only those are parsed)."""
    return [r for r in runs(cdir) if r.get("state") in states]


# ------------------------------------------------------------------ reusable answers
def cache_get(cdir, key, max_age=30 * 86400):
    con = db(cdir)
    with _LOCK:
        row = con.execute("SELECT body, at FROM cache WHERE key = ?", (key,)).fetchone()
    if not row or (max_age and time.time() - row[1] > max_age):
        return None
    return json.loads(row[0])


def cache_put(cdir, key, value, keep=5000):
    con = db(cdir)
    with _tx(con):
        con.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)", (key, _dump(value), int(time.time())))
        con.execute("DELETE FROM cache WHERE key NOT IN (SELECT key FROM cache ORDER BY at DESC LIMIT ?)", (keep,))


# ------------------------------------------------------------------ backups
def _whole(path):
    """Is this a complete, readable copy? An older version could leave an empty or half-written file behind."""
    try:
        con = sqlite3.connect(str(path))
        try:
            return con.execute("PRAGMA quick_check").fetchone()[0] == "ok" and bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='state'").fetchone())
        finally:
            con.close()
    except sqlite3.Error:
        return False


def backup_all(data_dir, keep_days=14):
    """Copy every project's database to data/_backups/YYYY-MM-DD/<project>.db (once per day), and drop copies older than keep_days.
    Returns the folder used. SQLite's backup copies a consistent picture even while Atlas is writing. A project that cannot be copied is written down and the others go on;
    its older copies are not dropped."""
    data_dir = Path(data_dir)
    day = time.strftime("%Y-%m-%d")
    dest = data_dir / "_backups" / day
    dest.mkdir(parents=True, exist_ok=True)
    failed = set()
    for f in sorted(data_dir.glob("*/atlas.db")):
        name = f.parent.name
        if name.startswith("_"):
            continue
        target = dest / f"{name}.db"
        if target.exists() and _whole(target):
            continue
        part = dest / f"{name}.db.part"                  # only a finished copy gets the real name
        try:
            part.unlink(missing_ok=True)
            src = db(f.parent)
            out = sqlite3.connect(str(part))
            try:
                with _LOCK:
                    src.backup(out)
            finally:
                out.close()
            part.replace(target)
        except Exception as exc:                                                 # noqa: BLE001
            failed.add(f"{name}.db")
            core.log_problem("store.backup_all", f"backing up the project “{name}”", exc, name)
            with contextlib.suppress(OSError):
                part.unlink(missing_ok=True)
    cut = time.time() - keep_days * 86400
    for old in (data_dir / "_backups").iterdir():
        try:
            if old.is_dir() and time.mktime(time.strptime(old.name, "%Y-%m-%d")) < cut:
                for x in old.iterdir():
                    if x.name not in failed:
                        x.unlink()
                old.rmdir()
        except (ValueError, OSError):
            continue
    return dest
