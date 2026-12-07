"""PWA domofonu: Web Push (VAPID ES256 + szyfrowanie aes128gcm, RFC 8030/8291/8292), subskrypcje w /data/push_subs.json.
Klucze VAPID w /data/vapid.json (generowane przy 1. uzyciu). Wymaga pakietu cryptography."""
import base64, json, os, threading, time, urllib.request, urllib.error, urllib.parse
import conf

SUBJECT = os.environ.get("VAPID_SUB", "mailto:nvr@example.com")
_LK = threading.RLock()
_LAST_RING = {}


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _keys():
    """(klucz prywatny EC, publiczny jako base64url punkt nieskompresowany)."""
    from cryptography.hazmat.primitives import serialization as S
    from cryptography.hazmat.primitives.asymmetric import ec
    with _LK:
        d = conf.load("vapid.json")
        if d.get("pem"):
            pk = S.load_pem_private_key(d["pem"].encode(), None)
        else:
            pk = ec.generate_private_key(ec.SECP256R1())
            d = {"pem": pk.private_bytes(S.Encoding.PEM, S.PrivateFormat.PKCS8, S.NoEncryption()).decode()}
            conf.save("vapid.json", d)
            try:
                os.chmod(conf.path("vapid.json"), 0o600)
            except OSError:
                pass
        pub = pk.public_key().public_bytes(S.Encoding.X962, S.PublicFormat.UncompressedPoint)
        return pk, _b64(pub)


def public_key():
    return _keys()[1]


def _jwt(aud):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    pk, _ = _keys()
    h = _b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    c = _b64(json.dumps({"aud": aud, "exp": int(time.time()) + 12 * 3600, "sub": SUBJECT}, separators=(",", ":")).encode())
    r, s = decode_dss_signature(pk.sign(f"{h}.{c}".encode(), ec.ECDSA(hashes.SHA256())))
    return f"{h}.{c}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def encrypt(sub, payload):
    """RFC 8291 (aes128gcm): sub = {'keys': {'p256dh','auth'}}, payload bytes -> cialo zadania."""
    from cryptography.hazmat.primitives import hashes, serialization as S
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    ua_pub, auth = _unb64(sub["keys"]["p256dh"]), _unb64(sub["keys"]["auth"])
    ep = ec.generate_private_key(ec.SECP256R1())
    as_pub = ep.public_key().public_bytes(S.Encoding.X962, S.PublicFormat.UncompressedPoint)
    secret = ep.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub))
    ikm = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\0" + ua_pub + as_pub).derive(secret)
    salt = os.urandom(16)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\0").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\0").derive(ikm)
    ct = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + (4096).to_bytes(4, "big") + bytes([len(as_pub)]) + as_pub + ct


def subs():
    return conf.load("push_subs.json").get("subs") or []


def add(sub, user="", ua=""):
    ep = (sub or {}).get("endpoint", "")
    if not ep.startswith("https://") or not (sub.get("keys") or {}).get("p256dh") or not sub["keys"].get("auth"):
        raise ValueError("bad subscription")
    with _LK:
        l = [s for s in subs() if s["endpoint"] != ep]
        l.append({"endpoint": ep, "keys": {"p256dh": sub["keys"]["p256dh"], "auth": sub["keys"]["auth"]}, "user": user, "ua": ua[:200], "ts": int(time.time())})
        conf.put("push_subs.json", "subs", l)
    return len(l)


def remove(endpoint):
    with _LK:
        l = subs()
        n = [s for s in l if s["endpoint"] != endpoint]
        if len(n) != len(l):
            conf.put("push_subs.json", "subs", n)
        return len(l) - len(n)


def send_one(sub, data, ttl=120, urgency="high"):
    """Jedna subskrypcja. Zwraca kod HTTP (None = blad sieci); 404/410 usuwa subskrypcje."""
    u = urllib.parse.urlparse(sub["endpoint"])
    tok = _jwt(f"{u.scheme}://{u.netloc}")
    rq = urllib.request.Request(sub["endpoint"], data=encrypt(sub, json.dumps(data).encode()), method="POST", headers={
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(ttl), "Urgency": urgency,
        "Authorization": f"vapid t={tok}, k={public_key()}"})
    try:
        with urllib.request.urlopen(rq, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            remove(sub["endpoint"])
        print("push", u.netloc, e.code, e.read()[:120], flush=True)
        return e.code
    except Exception as e:
        print("push", u.netloc, e, flush=True)
        return None


def notify(data, ttl=120):
    """Do wszystkich subskrypcji (rownolegle). Zwraca liste kodow."""
    out = []
    ts = [threading.Thread(target=lambda s=s: out.append(send_one(s, data, ttl)), daemon=True) for s in subs()]
    for t in ts:
        t.start()
    for t in ts:
        t.join(15)
    return out


_ACTIVE = {}      # cid -> token trwajacego dzwonienia (powtarzanie pushy)
REPEAT_S, REPEAT_MAX = 6, 10   # co 6 s, do ~1 min, dopoki dzwoni


def notify_ring(cid, name=""):
    """Dzwonek -> push; powtarzany co REPEAT_S (renotify = znowu dzwiek+wibracja) az do ring_end() lub ~1 min."""
    if time.time() - _LAST_RING.get(cid, 0) < 5 or not subs():
        return
    _LAST_RING[cid] = time.time()
    tok = object(); _ACTIVE[cid] = tok

    def run():
        for i in range(REPEAT_MAX):
            if _ACTIVE.get(cid) is not tok:
                return
            data = {"title": "🔔 DZWONEK: " + (name or "furtka"), "body": "Ktoś dzwoni do furtki" + (" (ponowione)" if i else ""),
                    "cam": int(cid), "tag": "ring", "ts": int(time.time())}
            print("push ring", cid, i, notify(data, ttl=30), flush=True)
            for _ in range(REPEAT_S * 2):
                if _ACTIVE.get(cid) is not tok:
                    return
                time.sleep(0.5)
        _ACTIVE.pop(cid, None)
    threading.Thread(target=run, daemon=True).start()


def ring_end(cid):
    """Koniec dzwonienia / odebrane / furtka otwarta: stop powtarzania i zamkniecie powiadomien."""
    if _ACTIVE.pop(cid, None) is not None:
        threading.Thread(target=lambda: notify({"close": "ring", "tag": "close"}, ttl=30), daemon=True).start()
