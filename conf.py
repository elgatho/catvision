"""Konfiguracja JSON w katalogu danych: odczyt z domyslna, zapis atomowy (tmp + os.replace), blokada watkowa."""
import os, json, threading

DATA = os.environ.get("REC_DIR", "/data")
_lock = threading.RLock()


def path(name):
    return name if os.path.isabs(name) else os.path.join(DATA, name)


def load(name, default=None):
    try:
        with open(path(name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {} if default is None else default


def save(name, obj):
    p = path(name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with _lock:
        tmp = "%s.%d.tmp" % (p, threading.get_ident())
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f)
        os.replace(tmp, p)


def put(name, key, value):
    """Odczyt-modyfikacja-zapis jednego klucza pod blokada."""
    with _lock:
        d = load(name)
        d[key] = value
        save(name, d)
