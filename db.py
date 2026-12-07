"""Jedyne miejsce otwierania baz SQLite (/data): timeout, WAL, busy_timeout."""
import os, sqlite3
from contextlib import contextmanager

DATA = os.environ.get("REC_DIR", "/data")


def connect(path, timeout=30):
    """path: pelna sciezka albo nazwa pliku w katalogu danych (np. "events.db")."""
    if not os.path.isabs(path) and os.sep not in path:
        path = os.path.join(DATA, path)
    c = sqlite3.connect(path, timeout=timeout)
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA busy_timeout=%d" % int(timeout * 1000))
    except sqlite3.Error:
        pass
    return c


@contextmanager
def tx(path, timeout=30):
    """with db.tx("events.db") as c: ... -> commit/rollback + zamkniecie."""
    c = connect(path, timeout)
    try:
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


# ---------- ochrona plikow SQLite (po uszkodzeniu naglowka nvr.db w v3.42: zapis TLS pod zly fd) ----------
_MAGIC = b"SQLite format 3\x00"
BACKUPS = os.path.join(DATA, "db_backups")


def guard(path, log=print):
    """Przy starcie: naglowek bazy bez 'SQLite format 3' -> naprawa 24 pierwszych bajtow (strona 4096, WAL), a gdy to nie pomoze,
    przywrocenie z najnowszej kopii dobowej. Kopia uszkodzonego pliku: <plik>.corrupt-<ts>. Zwraca True gdy plik w porzadku."""
    import shutil, time
    if not os.path.isfile(path) or os.path.getsize(path) < 100:
        return True
    with open(path, "rb") as f:
        head = f.read(16)
    if head == _MAGIC and _ok(path):
        return True
    ts = time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(path, "%s.corrupt-%s" % (path, ts))
    log("[db] %s uszkodzony - probuje naprawic naglowek" % path)
    if head != _MAGIC:
        with open(path, "r+b") as f:
            f.write(_MAGIC + bytes([0x10, 0x00, 2, 2, 0, 0x40, 0x20, 0x20]))
        if _ok(path):
            log("[db] %s: naglowek naprawiony" % path); return True
    base = os.path.basename(path)[:-3]
    cand = sorted(x for x in (os.listdir(BACKUPS) if os.path.isdir(BACKUPS) else []) if x.startswith(base + "-") and x.endswith(".db"))
    for x in reversed(cand):
        p = os.path.join(BACKUPS, x)
        if _ok(p):
            for suf in ("-wal", "-shm"):
                try: os.remove(path + suf)
                except OSError: pass
            shutil.copy2(p, path)
            log("[db] %s: przywrocony z kopii %s" % (path, x)); return True
    log("[db] %s: NIE UDALO SIE naprawic" % path)
    return False


def _ok(path):
    try:
        c = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=5)
        try: return c.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally: c.close()
    except sqlite3.Error:
        return False


def backup_once(names=("nvr.db",), keep=7, log=print):
    """Kopia dobowa przez sqlite backup API do /data/db_backups/<nazwa>-YYYYMMDD.db (tylko z poprawnych baz), zostaje `keep` ostatnich."""
    import time
    os.makedirs(BACKUPS, exist_ok=True)
    day = time.strftime("%Y%m%d")
    for n in names:
        src, dst = os.path.join(DATA, n), os.path.join(BACKUPS, "%s-%s.db" % (n[:-3], day))
        if not os.path.isfile(src) or not _ok(src):
            log("[db] backup %s pominiety (brak/uszkodzony)" % n); continue
        s = connect(src); d = sqlite3.connect(dst + ".tmp")
        try: s.backup(d)
        finally: d.close(); s.close()
        os.replace(dst + ".tmp", dst)
        old = sorted(x for x in os.listdir(BACKUPS) if x.startswith(n[:-3] + "-") and x.endswith(".db"))
        for x in old[:-keep]:
            os.remove(os.path.join(BACKUPS, x))


def backup_loop(names=("nvr.db",), every=6 * 3600):
    import time
    while True:
        try: backup_once(names)
        except Exception as e: print("[db] backup blad:", repr(e), flush=True)
        time.sleep(every)
