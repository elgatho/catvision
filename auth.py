"""Konta NVR: admin (Administrator) + opcjonalnie jeden Viewer. Trwale w /data/auth.json (klucz "users", chmod 600).
Haslo jawne - SDK (8000) i Digest tego wymagaja. Pierwszy start: konto admina tworzy sie w panelu (ekran "Set up") albo, opcjonalnie, z env NVR_USER/NVR_PASSWORD; NVR_RESET_ADMIN=1 nadpisuje haslo admina z env."""
import os, re, threading, hmac
import conf

FILE = "auth.json"
ADMIN, VIEWER = "Administrator", "Viewer"
_lock = threading.RLock()
_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")


def _users():
    return conf.load(FILE).get("users") or []


def _save(us):
    with _lock:
        conf.put(FILE, "users", us)
        try:
            os.chmod(conf.path(FILE), 0o600)
        except OSError:
            pass


def init(env_user, env_pw):
    """Wywolac przy starcie API: tworzy admina z env, gdy brak kont (lub NVR_RESET_ADMIN=1)."""
    with _lock:
        us = _users()
        reset = os.environ.get("NVR_RESET_ADMIN") == "1"
        adm = next((u for u in us if u["level"] == ADMIN), None)
        if adm is None and env_pw:   # bez hasla w env konto powstaje w panelu (pierwsze uruchomienie, /poc/setup)
            us.insert(0, {"name": env_user, "level": ADMIN, "password": env_pw}); _save(us)
        elif reset and env_pw:
            adm["name"], adm["password"] = env_user, env_pw; _save(us)


def configured():
    """Czy istnieje konto administratora (inaczej panel pokazuje ekran pierwszego uruchomienia)."""
    return any(u["level"] == ADMIN for u in users())


def setup(name, pw):
    """Pierwsze uruchomienie: utworzenie administratora z panelu. Zwraca None albo tekst bledu."""
    if not _NAME.match(name or ""):
        return "bad user name"
    if not valid_password(pw):
        return "password must be 8-64 printable ASCII characters"
    with _lock:
        if configured():
            return "already configured"
        _save([{"name": name, "level": ADMIN, "password": pw}])
    return None


def users():
    us = _users()
    if not us:   # proces bez init() (np. SDK przed pierwszym startem API)
        u, p = os.environ.get("NVR_USER", "admin"), os.environ.get("NVR_PASSWORD", "")
        return [{"name": u, "level": ADMIN, "password": p}] if p else []
    return us


def get(name):
    return next((u for u in users() if u["name"] == name), None)


def admin():
    return next((u for u in users() if u["level"] == ADMIN), {"name": "admin", "level": ADMIN, "password": ""})


def check(name, pw):
    """Poziom konta przy poprawnym hasle, inaczej None (stala czasowo)."""
    u = get(str(name))
    ok = hmac.compare_digest(str(pw).encode(), (u["password"] if u else "\0").encode())
    return u["level"] if u and ok else None


def public():
    return [{"name": u["name"], "level": u["level"]} for u in users()]


def valid_password(pw):
    return isinstance(pw, str) and 8 <= len(pw) <= 64 and all(32 <= ord(c) < 127 for c in pw)


def set_user(name, pw, level):
    """Admin: zmiana hasla. Viewer: utworzenie/zmiana (jeden - inna nazwa zastepuje istniejacego). Zwraca None albo tekst bledu."""
    if not _NAME.match(name or ""):
        return "bad user name"
    if not valid_password(pw):
        return "password must be 8-64 printable ASCII characters"
    with _lock:
        us = _users()
        cur = next((u for u in us if u["name"] == name), None)
        if cur and cur["level"] == ADMIN:
            cur["password"] = pw
        elif level == VIEWER and not cur:
            if any(u["level"] == ADMIN and u["name"] == name for u in us):
                return "name taken"
            us = [u for u in us if u["level"] != VIEWER] + [{"name": name, "level": VIEWER, "password": pw}]
        elif cur:
            cur["password"] = pw
        else:
            return "unknown user"
        _save(us)
    return None


def delete_viewer(name):
    with _lock:
        us = _users()
        n = [u for u in us if not (u["name"] == name and u["level"] == VIEWER)]
        if len(n) == len(us):
            return False
        _save(n)
    return True
