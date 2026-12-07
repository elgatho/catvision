#!/usr/bin/env python3
"""Smoke test NVR PoC (stdlib, z hosta). Uzycie: python3 tests/smoke.py http://192.0.2.10 [--container <container>]
Haslo: env NVR_PASSWORD, w razie braku odczyt z env kontenera. Kod wyjscia != 0 przy FAIL."""
import sys, os, re, json, time, socket, subprocess, urllib.request, urllib.error, urllib.parse, hashlib

args = [a for a in sys.argv[1:] if not a.startswith("--")]
HOST = (args[0] if args else "http://127.0.0.1").rstrip("/")
CONT = "catvision"
for i, a in enumerate(sys.argv):
    if a == "--container" and i + 1 < len(sys.argv):
        CONT = sys.argv[i + 1]
H = urllib.parse.urlparse(HOST).hostname
BASE = HOST   # od 3.25 panel/ISAPI na :80 (bez :8080)
USER = "admin"


def dexec(*cmd, timeout=60):
    return subprocess.run(["docker", "exec", CONT, *cmd], capture_output=True, text=True, timeout=timeout)


def get_pw():
    pw = os.environ.get("NVR_PASSWORD")
    if pw:
        return pw
    r = subprocess.run(["docker", "exec", CONT, "printenv", "NVR_PASSWORD"], capture_output=True, text=True)
    return r.stdout.strip()


PW = get_pw()


def digest_get(path, timeout=10):
    pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    pm.add_password(None, BASE, USER, PW)
    op = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(pm))
    return op.open(BASE + path, timeout=timeout)


def tag(x, t):
    m = re.search(rf"<{t}>(.*?)</{t}>", x, re.S)
    return m.group(1) if m else ""


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def encode_pwd(password, challenge, user, salt, iterations, irreversible):
    if irreversible:
        i = sha(user + salt + password); i = sha(i + challenge)
        for _ in range(2, iterations):
            i = sha(i)
    else:
        i = sha(password) + challenge
        for _ in range(1, iterations):
            i = sha(i)
    return i


RESULTS = []


def check(name):
    def deco(fn):
        try:
            msg = fn() or ""
            RESULTS.append((name, True, msg))
        except Exception as e:
            RESULTS.append((name, False, f"{type(e).__name__}: {e}"))
        return fn
    return deco


@check("ISAPI deviceInfo (Digest) = 200")
def _():
    r = digest_get("/ISAPI/System/deviceInfo")
    assert r.status == 200, r.status
    return tag(r.read().decode(), "model")


@check("Logowanie sesyjne panelu")
def _():
    def req(url, data=None, method="GET"):
        r = urllib.request.Request(url, data=data.encode() if data else None, method=method)
        try:
            return urllib.request.urlopen(r, timeout=10).read().decode()
        except urllib.error.HTTPError as e:
            return f"HTTP {e.code} " + e.read().decode()
    cap = req(f"{BASE}/ISAPI/Security/sessionLogin/capabilities?username={USER}")
    sid, ch, salt = tag(cap, "sessionID"), tag(cap, "challenge"), tag(cap, "salt")
    it, irr = int(tag(cap, "iterations")), tag(cap, "isIrreversible") == "true"
    pwd = encode_pwd(PW, ch, USER, salt, it, irr)
    body = f"<SessionLogin><userName>{USER}</userName><password>{pwd}</password><sessionID>{sid}</sessionID></SessionLogin>"
    res = req(f"{BASE}/ISAPI/Security/sessionLogin", body, "POST")
    assert "<statusValue>200" in res, res[:200]


ENABLED = []
H264_CAMS = {8}


@check("/poc/enabled i /poc/storage")
def _():
    en = json.loads(digest_get("/poc/enabled").read())
    ENABLED.extend(int(k) for k, v in en.items() if v)
    st = json.loads(digest_get("/poc/storage").read())
    assert ENABLED and st["disks"], "brak kamer lub dyskow"
    return f"kamer: {len(ENABLED)}, dyskow: {len(st['disks'])}"


@check("RTSP 7681: ffprobe kazdej wlaczonej kamery")
def _():
    bad = []
    for pos, n in enumerate(sorted(ENABLED), 1):   # kanal RTSP = pozycja wsrod aktywnych kamer
        if n in H264_CAMS: continue      # serwer RTSP 7681 ma SDP H265 (znane ograniczenie, kamery ONVIF/H264)
        r = dexec("ffprobe", "-v", "error", "-rtsp_transport", "tcp", "-show_entries", "stream=codec_name",
                  "-of", "csv=p=0", f"rtsp://{USER}:{PW}@127.0.0.1:7681/Streaming/Channels/{pos}01", timeout=40)
        if r.returncode or not r.stdout.strip():
            bad.append(f"{n}: {r.stderr.strip()[:80]}")
    assert not bad, "; ".join(bad)
    return f"{len(ENABLED)} OK"


def seg_total():
    r = dexec("python3", "-c", "import sqlite3;c=sqlite3.connect('/data/index.db',timeout=30);"
              "print(c.execute('select count(*),coalesce(max(end),0) from rec').fetchone())")
    return r.stdout.strip()


@check("Nagrywanie: segmenty rosna (2 odczyty co 30 s)")
def _():
    r1 = dexec("sh", "-c", "find /disks -name 's*_*.mkv' -newermt '-60 seconds' -printf '%s\\n' | sort -n | tail -1; "
               "find /disks -name 's*_*.mkv' -newermt '-60 seconds' | wc -l").stdout.split()
    a = seg_total(); time.sleep(30); b = seg_total()
    assert a != b, f"index.db bez zmian: {a}"
    return f"{a} -> {b}"


@check("SDK 8000: handshake (pakiet 1 -> wyzwanie z MAGIC)")
def _():
    import struct, random
    magic = bytes.fromhex("05013d4b")
    n = random.getrandbits(1023) | (1 << 1023) | 1
    der = bytes([0x30, 0x81, 0x89, 0x02, 0x81, 0x81, 0x00]) + n.to_bytes(128, "big") + bytes([0x02, 0x03, 1, 0, 1])
    f = bytearray(224)
    f[0:4] = struct.pack(">I", 224); f[16:20] = magic; f[36:41] = b"smoke"; f[84:224] = der
    s = socket.create_connection((H, 8000), 5); s.settimeout(5)
    s.sendall(bytes(f))
    d = s.recv(4096)
    s.close()
    assert len(d) > 16 and d[12:16] == magic, f"zla odpowiedz: {d[:24].hex()}"
    return f"{len(d)} B"


@check("MQTT: discovery (retain) na homeassistant/#")
def _():
    host = dexec("printenv", "MQTT_HOST").stdout.strip()
    assert host, "MQTT_HOST pusty"

    def rl(n):
        o = b""
        while True:
            d, n = n % 128, n // 128
            o += bytes([d | (128 if n else 0)])
            if not n:
                return o

    def st(b):
        return len(b).to_bytes(2, "big") + b
    s = socket.create_connection((host, 1883), 5); s.settimeout(5)
    body = st(b"MQTT") + bytes([4, 2]) + (30).to_bytes(2, "big") + st(b"nvr-smoke")
    s.sendall(b"\x10" + rl(len(body)) + body)
    assert s.recv(4)[3] == 0, "CONNACK"
    sub = (1).to_bytes(2, "big") + st(b"homeassistant/#") + b"\x00"
    s.sendall(b"\x82" + rl(len(sub)) + sub)
    end = time.time() + 5; buf = b""
    try:
        while time.time() < end:
            buf += s.recv(65536)
    except socket.timeout:
        pass
    s.close()
    assert b"catvision" in buf, "brak retained discovery catvision"
    assert b"homeassistant/event/catvision_" in buf, "brak discovery event domofonu (F2)"
    assert b"_door1/config" in buf, "brak discovery binary_sensor kontaktronu (F2)"
    assert b"door2_open" not in buf, "pozostalosc discovery door2_open (F2)"


@check("Logi: 0 x Traceback (ostatnie 10 min)")
def _():
    r = subprocess.run(["docker", "logs", "--since", "10m", CONT], capture_output=True, text=True)
    n = (r.stdout + r.stderr).count("Traceback")
    assert n == 0, f"{n} Traceback"


fails = 0
for name, ok, msg in RESULTS:
    print(("PASS" if ok else "FAIL"), "-", name, "-", msg)
    fails += not ok
print(f"\n{len(RESULTS) - fails}/{len(RESULTS)} PASS")
sys.exit(1 if fails else 0)
