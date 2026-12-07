"""Kopia konfiguracji: tar.gz z nvr.db (sqlite backup API), /data/*.json, tls/*.pem; bez nagran, index.db, snapshotow, webs. ?events=1 dodaje events.db."""
import io, os, re, shutil, sqlite3, tarfile, tempfile, time
import conf

D = os.environ.get("REC_DIR", "/data")
_JSON = re.compile(r"^[A-Za-z0-9_.-]+\.json$")
_SKIP = ("sdk_sesskeys.json",)
_ALLOWED = re.compile(r"^(nvr\.db|events\.db|[A-Za-z0-9_.-]+\.json|tls/(cert|key)\.pem)$")


def _snap(src, dst):
    a = sqlite3.connect(src, timeout=30); b = sqlite3.connect(dst)
    try:
        a.backup(b)
    finally:
        b.close(); a.close()


def export(events=False, build="dev"):
    buf = io.BytesIO()
    with tempfile.TemporaryDirectory() as t, tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for n in ["nvr.db"] + (["events.db"] if events else []):
            if os.path.isfile(os.path.join(D, n)):
                _snap(os.path.join(D, n), os.path.join(t, n)); tf.add(os.path.join(t, n), n)
        for n in sorted(os.listdir(D)):
            if _JSON.match(n) and n not in _SKIP and os.path.isfile(os.path.join(D, n)):
                tf.add(os.path.join(D, n), n)
        for n in ("cert.pem", "key.pem"):
            p = os.path.join(D, "tls", n)
            if os.path.isfile(p):
                tf.add(p, "tls/" + n)
    return "nvr-config-%s-%s.tar.gz" % (build, time.strftime("%Y%m%d-%H%M")), buf.getvalue()


def restore(data):
    """Zwraca liste przywroconych plikow; ValueError przy blednym archiwum. Obecne pliki -> /data/backup_before_restore/."""
    try:
        tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    except tarfile.TarError as e:
        raise ValueError("not a tar.gz archive")
    mem = [m for m in tf.getmembers()]
    if not mem or len(mem) > 100:
        raise ValueError("empty or too large archive")
    for m in mem:
        if not m.isfile() or not _ALLOWED.match(m.name) or m.size > 200 * 1024 * 1024:
            raise ValueError("unexpected entry: " + m.name[:60])
    if not any(m.name == "nvr.db" for m in mem):
        raise ValueError("nvr.db missing - not a config backup")
    bk = os.path.join(D, "backup_before_restore"); shutil.rmtree(bk, ignore_errors=True); os.makedirs(os.path.join(bk, "tls"))
    done = []
    for m in mem:
        dst = os.path.join(D, m.name)
        if os.path.isfile(dst):
            shutil.copy2(dst, os.path.join(bk, m.name))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        tmp = dst + ".new"
        with open(tmp, "wb") as f:
            shutil.copyfileobj(tf.extractfile(m), f)
        if m.name.endswith(".db"):
            for suf in ("-wal", "-shm", "-journal"):
                try: os.remove(dst + suf)
                except OSError: pass
        os.replace(tmp, dst)
        if m.name in ("auth.json", "tls/key.pem"):
            os.chmod(dst, 0o600)
        done.append(m.name)
    return done
