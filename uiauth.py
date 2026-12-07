"""Sesja nowego UI: cookie nvrui=<wygasniecie>.<hmac>, bezstanowe (przezywa restart; zmiana hasla uniewaznia)."""
import hmac, hashlib, time, re
import auth

TTL = 12 * 3600
COOKIE = "nvrui"
_fail = {}   # ip -> (liczba, czas ostatniej)


def _key(name, pw):
    return hashlib.sha256(("nvrui|" + name + "|" + pw).encode()).digest()


def make(name, ttl=TTL):
    """Cookie: <wygasniecie>.<nazwa hex>.<hmac> (klucz zalezy od hasla konta - zmiana hasla uniewaznia sesje)."""
    u = auth.get(name)
    exp, nm = str(int(time.time()) + ttl), name.encode().hex()
    return exp + "." + nm + "." + hmac.new(_key(name, u["password"]), (exp + "." + nm).encode(), hashlib.sha256).hexdigest()


def valid(cookie_header):
    """Nazwa zalogowanego konta albo None."""
    m = re.search(r"(?:^|;\s*)%s=(\d+)\.([0-9a-f]+)\.([0-9a-f]{64})" % COOKIE, cookie_header or "")
    if not m or int(m.group(1)) < time.time():
        return None
    try:
        name = bytes.fromhex(m.group(2)).decode()
    except ValueError:
        return None
    u = auth.get(name)
    if not u:
        return None
    exp = hmac.new(_key(name, u["password"]), (m.group(1) + "." + m.group(2)).encode(), hashlib.sha256).hexdigest()
    return name if hmac.compare_digest(m.group(3), exp) else None


def check_login(user, password):
    return auth.check(user, password)


def throttle(ip):
    """Sekundy do odczekania po nieudanych probach z tego IP (1 s po 1. bledzie... max 10 s)."""
    n, t = _fail.get(ip, (0, 0))
    return min(10, n) if time.time() - t < 300 else 0


def failed(ip):
    n, t = _fail.get(ip, (0, 0))
    _fail[ip] = ((n + 1) if time.time() - t < 300 else 1, time.time())


def ok(ip):
    _fail.pop(ip, None)


def cookie_header(value, max_age=TTL):
    return "%s=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d" % (COOKIE, value, max_age)
