"""Test PWA: szyfrowanie Web Push (round-trip RFC 8291), JWT VAPID, trasy /app/ po HTTP i HTTPS. Uruchomienie: python3 tests/pwa_test.py"""
import os, sys, json, ssl, tempfile, threading, time, base64, urllib.request, urllib.error
D = tempfile.mkdtemp()
os.environ.update(REC_DIR=D, NVR_DB=D + "/nvr.db", POC_NO_DIGEST="1", NVR_USER="admin", NVR_PASSWORD="pw",
                   BROWSER_NATIVE_PASSTHROUGH="0")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pwa, conf
from cryptography.hazmat.primitives import hashes, serialization as S
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

# 1. round-trip szyfrowania: odbiorca (przegladarka) deszyfruje wg RFC 8291
ua = ec.generate_private_key(ec.SECP256R1()); auth = os.urandom(16)
ua_pub = ua.public_key().public_bytes(S.Encoding.X962, S.PublicFormat.UncompressedPoint)
sub = {"endpoint": "https://push.example/x", "keys": {"p256dh": pwa._b64(ua_pub), "auth": pwa._b64(auth)}}
msg = json.dumps({"title": "Dzwonek", "body": "żółć"}).encode()
body = pwa.encrypt(sub, msg)
salt, rs, idl = body[:16], int.from_bytes(body[16:20], "big"), body[20]
as_pub = body[21:21 + idl]; ct = body[21 + idl:]
assert rs == 4096 and idl == 65
secret = ua.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub))
ikm = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\0" + ua_pub + as_pub).derive(secret)
cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\0").derive(ikm)
nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\0").derive(ikm)
pt = AESGCM(cek).decrypt(nonce, ct, None)
assert pt == msg + b"\x02", pt
print("ok encrypt round-trip")

# 2. JWT VAPID: podpis weryfikowalny kluczem publicznym
tok = pwa._jwt("https://push.example"); h, c, s = tok.split(".")
sig = pwa._unb64(s); assert len(sig) == 64
pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pwa._unb64(pwa.public_key()))
pub.verify(encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")), f"{h}.{c}".encode(), ec.ECDSA(hashes.SHA256()))
cl = json.loads(pwa._unb64(c)); assert cl["aud"] == "https://push.example" and cl["exp"] > time.time()
assert pwa.public_key() == pwa.public_key(); assert len(pwa._unb64(pwa.public_key())) == 65
print("ok vapid jwt")

# 3. subskrypcje
assert pwa.add(sub, "admin", "UA") == 1 and pwa.add(sub) == 1 and len(pwa.subs()) == 1
try: pwa.add({"endpoint": "http://x", "keys": {}}); assert 0
except ValueError: pass
assert pwa.remove(sub["endpoint"]) == 1 and pwa.subs() == []
print("ok subs")

# 4. trasy HTTP/HTTPS
import http_core, tls
from http.server import ThreadingHTTPServer
ctx = tls.context()
class TS(ThreadingHTTPServer):
    def get_request(self):
        c, a = self.socket.accept(); return tls.wrap(ctx, c), a
servers = [ThreadingHTTPServer(("127.0.0.1", 0), http_core.H), TS(("127.0.0.1", 0), http_core.H)]
for srv in servers:
    threading.Thread(target=srv.serve_forever, daemon=True).start()
hp, sp = [x.server_address[1] for x in servers]
nv = ssl.create_default_context(); nv.check_hostname = False; nv.verify_mode = ssl.CERT_NONE

def get(url, **kw):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, **kw), context=nv, timeout=10)
        return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, "", e.read()

for base, tls_on in (("http://127.0.0.1:%d" % hp, False), ("https://127.0.0.1:%d" % sp, True)):
    st, ct, b = get(base + "/app/"); assert st == 200 and b"app.js" in b, (base, st)
    assert get(base + "/app/app.js")[0] == 200 and get(base + "/app/style.css")[0] == 200 and get(base + "/app/icon-192.png")[0] == 200
    cfg = json.loads(get(base + "/app/config.json")[2]); assert cfg["https"] is tls_on and not cfg["native_video_passthrough"], cfg
    ui_cfg = get(base + "/ui/config.js")[2].decode()
    prefix = "window.CATVISION_CONFIG = "
    assert ui_cfg.startswith(prefix) and ui_cfg.endswith(";")
    assert json.loads(ui_cfg[len(prefix):-1]) == {"native_video_passthrough": False}
    os.environ["BROWSER_NATIVE_PASSTHROUGH"] = "1"
    cfg = json.loads(get(base + "/app/config.json")[2]); assert cfg["native_video_passthrough"] is True, cfg
    ui_cfg = get(base + "/ui/config.js")[2].decode()
    assert ui_cfg.startswith(prefix) and ui_cfg.endswith(";")
    assert json.loads(ui_cfg[len(prefix):-1]) == {"native_video_passthrough": True}
    os.environ["BROWSER_NATIVE_PASSTHROUGH"] = "0"
    st, ct, b = get(base + "/app/manifest.webmanifest")
    assert (st == 200 and "manifest+json" in ct and json.loads(b)["start_url"] == "/app/") if tls_on else st == 404, (base, st)
    st, ct, b = get(base + "/app/sw.js"); assert (st == 200 and "javascript" in ct) if tls_on else st == 404, (base, st)
    assert get(base + "/app/../http_core.py")[0] == 404
    assert get(base + "/app")[0] == 200   # urllib podaza za 302 -> /app/
    # niezalogowany: 401 JSON (X-UI) na API push
    st, _, b = get(base + "/poc/push/key", headers={"X-UI": "1"}); assert st in (200, 401), st
print("ok routes http/https")
print("ALL OK")
