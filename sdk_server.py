#!/usr/bin/env python3
"""Emulator serwera SDK (port 8000) - ETAP 1: handshake logowania (5 pakietow, magic 05013d4b).
Protokol i formula H9 wg SDK.md (potwierdzone na zywo na wlasnym urzadzeniu):
  A = HMAC-MD5(key=challenge, msg=user)
  B = HMAC-MD5(key=challenge, msg=SHA256(user+s64+haslo).hexdigest())
Po udanym logowaniu wysyla odpowiedz 268 B (szablon z przechwytu) i trzyma polaczenie,
logujac dalszy ruch do stdout (komendy po zalogowaniu - kolejny etap).
Konfiguracja: NVR_USER, NVR_PASSWORD, SDK_PORT (domyslnie 8000), SDK_SALT.
"""
import calendar, sys, hashlib, json, os, hmac, os, secrets, socket, struct, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

MAGIC = bytes.fromhex("05013d4b")
USER = os.environ.get("NVR_USER", "admin")
PASSWORD = os.environ.get("NVR_PASSWORD", "")
PORT = int(os.environ.get("SDK_PORT", "8000"))
SALT = os.environ.get("SDK_SALT", "nvr-poc-sdk")
TPL = bytearray(bytes.fromhex(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_login_tpl.hex")).read().strip()))


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def s64_for(user):
    return hashlib.sha256((SALT + ":" + user).encode()).hexdigest()   # 64 znaki ascii-hex, stabilne per user


def rd(s, n):
    b = b""
    while len(b) < n:
        d = s.recv(n - len(b))
        if not d:
            raise EOFError("eof %d/%d have=%s" % (len(b), n, b[:64].hex()))
        b += d
    return b


def frame(s):
    h = rd(s, 16)
    total = struct.unpack(">I", h[:4])[0]
    if not 16 <= total <= 65536:
        raise ValueError("bad len %d hdr=%s" % (total, h.hex()))
    return h + rd(s, total - 16)


def der_items(b):
    """Minimalny parser DER: SEQUENCE{INTEGER n, INTEGER e} (PKCS#1 RSAPublicKey)."""
    def tlv(i):
        t = b[i]; l = b[i + 1]; i += 2
        if l & 0x80:
            k = l & 0x7f; l = int.from_bytes(b[i:i + k], "big"); i += k
        return t, i, l
    t, i, l = tlv(0)
    assert t == 0x30
    out = []
    for _ in range(2):
        t, j, l = tlv(i)
        assert t == 0x02
        out.append(int.from_bytes(b[j:j + l], "big")); i = j + l
    return out


def rsa_enc(pt, n, e):
    k = (n.bit_length() + 7) // 8
    pad = bytes(secrets.randbelow(255) + 1 for _ in range(k - 3 - len(pt)))
    m = int.from_bytes(b"\x00\x02" + pad + b"\x00" + pt, "big")
    return pow(m, e, n).to_bytes(k, "big")


def load_replay():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_replay.json")) as fh:
            return {k: bytes.fromhex(v) for k, v in json.load(fh).items()}
    except (OSError, ValueError):
        return {}


REPLAY = load_replay()
BY_CMD = {}
for _k, _v in REPLAY.items():
    BY_CMD.setdefault(_k.split(":")[0], _v)


IPPARA = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_ipparacfg.bin"), "rb").read() if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_ipparacfg.bin")) else b""
IPCH_MAX = int(os.environ.get("SDK_IPCH_MAX", "16"))   # =8 przywraca stare zachowanie (rollback bez zmiany obrazu)


def _cid(ch):
    """Numer kanalu SDK (1..N po kolei wsrod aktywnych kamer) -> id kamery; brak = 0."""
    try:
        import cams
        return cams.cid_of(ch) or 0
    except Exception:
        return ch


def _slots(cams):
    """Lista wpisow kanalow SDK: indeks i <-> kanal i+1 (wg cams.chan_of, domofon ma staly kanal); puste miejsce = None."""
    act = [c for c in cams.list_cams() if c.get("ip") and c.get("enabled", 1)]
    ch = {c["id"]: cams.chan_of(c["id"]) for c in act}
    top = max([v for v in ch.values() if v] or [0])
    sl = [None] * top
    for c in act:
        if ch[c["id"]]: sl[ch[c["id"]] - 1] = c
    return sl


def n_ipchan():
    try:
        import cams
        return min(len(_slots(cams)), IPCH_MAX)
    except Exception:
        return 8


def ipara_for_cams():
    """Lista kanalow IP: tylko kanaly z kamera w bazie (entry i <-> kanal 0x21+i); reszta wylaczona.
    Wpisy 0-7 pochodza z przechwytu prawdziwego NVR; wpisy >=8 (kamery 9+) klonujemy z wpisu 0 (dane urzadzenia + blok trybu strumienia),
    podmieniajac IP i numer kanalu."""
    b = bytearray(IPPARA)
    ST = 28 + 176 * 64   # poczatek bloku trybu strumienia: 64 x 256 B
    try:
        import cams
        act = _slots(cams)[:IPCH_MAX]   # kanal SDK i+1 = cams.chan_of (domofon ma staly kanal)
    except Exception:
        return bytes(b)
    tdev, tstr = bytes(IPPARA[28:28 + 176]), bytes(IPPARA[ST:ST + 256])
    last = 0
    for i in range(min(IPCH_MAX, 64)):
        o, so = 28 + 176 * i, ST + 256 * i
        if i < len(act) and act[i]:
            last = i + 1
            if i >= 8:
                b[o:o + 176] = tdev
                b[so:so + 256] = tstr
                b[so + 5] = i + 1
            try: b[o + 116:o + 120] = bytes(reversed([int(x) for x in act[i]["ip"].split(".")]))
            except (ValueError, KeyError, TypeError): pass
        else:
            b[o:o + 176] = bytes(176)
            if i >= 8: b[so:so + 256] = bytes(256)
    struct.pack_into(">I", b, 12, last)
    return bytes(b)


SESSKEYS = {}   # E_K(0) (ogon zadania) -> K = chal[:16]   (trwale w /data/sdk_sesskeys.json - przezyje restart)
SESSFILE = os.environ.get("SDK_SESSFILE", "/data/sdk_sesskeys.json")
try:
    SESSKEYS = {bytes.fromhex(k): bytes.fromhex(v) for k, v in json.load(open(SESSFILE)).items()}
except (OSError, ValueError):
    pass


def _save_sess():
    try:
        tmp = SESSFILE + ".tmp"
        json.dump({k.hex(): v.hex() for k, v in SESSKEYS.items()}, open(tmp, "w")); os.replace(tmp, SESSFILE)
    except OSError:
        pass


def aes_ecb(k, b):
    import sys; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import sdk_aes
    return sdk_aes.ecb_encrypt(k, b)


def isapi_tunnel(addr, f):
    """0x117000: ISAPI przez port 8000 (tekst 'GET /ISAPI/...\\r\\n' po 01000000). Przekazuje do api:8080."""
    import re, urllib.request, urllib.error
    m = re.search(rb"(GET|PUT|POST|DELETE) (/\S*)", f[32:])
    if not m:
        log(addr, "0x117000 nierozpoznane zadanie %s" % f[32:120].hex()); return b""
    meth, path = m.group(1).decode(), m.group(2).decode()
    data = None
    sep = f.find(b"\r\n\r\n", 32)
    if meth != "GET" and sep >= 0:
        data = f[sep + 4:] or None
    try:
        rq = urllib.request.Request(os.environ.get("ISAPI_URL", "http://api:8080") + path, data=data, method=meth)
        try:
            with urllib.request.urlopen(rq, timeout=10) as rs: body, code = rs.read(), rs.status
        except urllib.error.HTTPError as e: body, code = e.read(), e.code
    except Exception as e:
        log(addr, "0x117000 %s %s blad %r" % (meth, path, e)); body, code = b"", 0
    log(addr, "0x117000 %s %s -> %d %dB" % (meth, path, code, len(body)))
    hdr = secrets.token_bytes(3) + b"\0" + bytes.fromhex("0000000100000000")
    return struct.pack(">I", 28 + len(body)) + hdr + struct.pack(">I", len(body)) + bytes(8) + body


def _load_stream():
    d = os.path.dirname(os.path.abspath(__file__))
    try:
        return open(os.path.join(d, "sdk_stream.bin"), "rb").read(), json.load(open(os.path.join(d, "sdk_stream.json")))
    except OSError:
        pass
    # publiczne repo/obraz: bez nagrania z NVR, wystarcza 64 B naglowka IMKH (live uzywa tylko STREAM[:64])
    try:
        return open(os.path.join(d, "sdk_stream_head.bin"), "rb").read(), []
    except OSError:
        return b"", []
STREAM, STREAM_T = _load_stream()


def live_view(c, addr, f):
    """0x30000: strumien IMKH z przechwytu (ta sama zawartosc dla kazdego kanalu), tempo wg oryginalu."""
    stop = threading.Event()
    ch = _cid(int.from_bytes(f[32:36], "big") - 0x20)
    cam = None
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import cams
        cam = cams.get_cam(ch)
        if cam and not (cam.get("ip") and cam.get("user") and cam.get("enabled", 1)): cam = None
    except Exception as e:
        log(addr, "0x30000 cams blad %r" % (e,))
    # pole S (f[36:40]) w 0x30000: 0 = strumien glowny (HD), 1 = podstrumien (SD) - jak dwStreamType w SDK Hik
    sub = int.from_bytes(f[36:40], "big") != 0
    def send_live():
        import sdk_live
        try:
            codec = sdk_live.source_codec(cam, sub)
            sdk_codec = "h265" if codec == "h264" and sdk_live.H264_TRANSCODE else codec
            hk = bytearray(STREAM[:64])
            hk[30:32] = sdk_live.sdk_video_codec_field(sdk_codec)
            if os.environ.get("SDK_AUDIO", "1") != "0":
                hk[32:34] = int(os.environ.get("SDK_AUDIO_FMT", "0x7110"), 16).to_bytes(2, "little")
            c.sendall(bytes(hk)); n = 0
            for pkt in sdk_live.shared(cam, stop, sub):
                c.sendall(pkt); n += len(pkt)
        except OSError: pass
        log(addr, "0x30000 zywy koniec")
    def send():
        if cam: return send_live()
        log(addr, "0x30000 kanal bez kamery -> pusto (bez strumienia)"); return
        t0 = time.time(); pos = 0
        for dt, n in STREAM_T:
            w = t0 + dt - time.time()
            if w > 0 and stop.wait(w): return
            if stop.is_set(): return
            try: c.sendall(STREAM[pos:pos + n])
            except OSError: return
            pos += n
        log(addr, "0x30000 koniec nagrania (%dB)" % pos)
    codec = "unknown"
    if cam:
        try:
            import sdk_live
            codec = sdk_live.source_codec(cam, sub)
            if codec == "h264" and sdk_live.H264_TRANSCODE: codec = "h265 (transcoded)"
        except Exception as e:
            log(addr, "0x30000 codec probe error: %r" % e)
    log(addr, "0x30000 kanal=%s strumien=%s codec=%s -> %s" % (f[32:36].hex(), "SD(sub)" if sub else "HD(main)", codec, ("ZYWY z kamery %s" % cam["name"]) if cam else "nagranie %dB" % len(STREAM)))
    th = threading.Thread(target=send, daemon=True); th.start()
    c.settimeout(120)
    try:
        while True:
            g = frame(c)
            log(addr, "0x30000 klient cmd 0x%x len=%d" % (int.from_bytes(g[12:16], "big"), len(g)))
    finally:
        stop.set()


REC_DIR = os.environ.get("REC_DIR", "/data")


def rec_segments(cid, t0, t1):
    """Segmenty nagran kamery cid nakladajace sie na [t0,t1] (epoch): [(name, start, stop, size, path)]."""
    import glob, re
    out = []
    import storage
    paths = []
    for d in storage.disks():
        paths += glob.glob("%s/cam%d/s*_*.mkv" % (d["path"], cid))
    for p in sorted(paths, key=os.path.basename):
        m = re.search(r"_(\d{8})_(\d{6})\.mkv$", p)
        if not m: continue
        try:
            st = calendar.timegm(time.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")); sz = os.path.getsize(p)
            en = calendar.timegm(time.localtime(os.path.getmtime(p)))   # urzadzenie podaje czas lokalny jak UTC
        except (OSError, ValueError): continue
        if en <= st or sz < 1000: continue
        if en >= t0 and st <= t1:
            out.append(("ch%04d_%s%s" % (cid, m.group(1), m.group(2)), int(st), int(en), sz, p))
    main = [(o[1], o[2]) for o in out if os.path.basename(o[4]).startswith("s1_")]       # dwustrumieniowo: sub tylko tam, gdzie brak main
    return [o for o in out if os.path.basename(o[4]).startswith("s1_") or not any(a < o[2] and o[1] < b for a, b in main)]


def file_search(c, addr, f):
    """0x111040: NET_DVR_FindFile_V40 -> lista plikow (wzorzec odpowiedzi z prawdziwego rejestratora)."""
    ch = _cid(int.from_bytes(f[32:36], "big") - 0x20)
    b = f[32:]
    try:
        i = next(k for k in range(0, len(b) - 48, 4) if b[k:k + 4] == bytes.fromhex("000007ea"))
        v = [int.from_bytes(b[i + 4 * j:i + 4 * j + 4], "big") for j in range(6)]
        w = [int.from_bytes(b[i + 24 + 4 * j:i + 24 + 4 * j + 4], "big") for j in range(6)]
        t0 = calendar.timegm((v[0], v[1], v[2], v[3], v[4], v[5], 0, 0, 0)); t1 = calendar.timegm((w[0], w[1], w[2], w[3], w[4], w[5], 0, 0, 0))
    except (StopIteration, ValueError, OverflowError):
        log(addr, "0x111040 nie moge odczytac zakresu: %s" % b.hex()); return
    segs = rec_segments(ch, t0, t1) if ch > 0 else []
    log(addr, "0x111040 kanal=%d zakres %s..%s -> %d plikow" % (ch, time.strftime("%F %T", time.gmtime(t0)), time.strftime("%F %T", time.gmtime(t1)), len(segs)))
    out = bytes.fromhex("000000100000013b0000000100000000")
    out += struct.pack(">II", 8, 0x19)
    for k in range(0, len(segs), 10):
        part = segs[k:k + 10]
        body = struct.pack(">II", 0x1b, len(part))
        for name, st, en, sz, _ in part:
            body += name.encode().ljust(32, b"\0") + struct.pack(">IIII", st, en, sz, 0) + bytes(32)
        out += struct.pack(">I", len(body) + 4) + body
    out += struct.pack(">II", 8, 0x1a)
    c.sendall(out)


PB_HEAD = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_pb_head.bin"), "rb").read() if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_pb_head.bin")) else b""


def playback(c, addr, f):
    """0x30102: odtwarzanie po czasie. Odpowiedz: 44B + 64B(IMKH) + ramki [len4][0x14][dane MPEG-PS] + 00000008 00000015."""
    import subprocess, tempfile
    ch = _cid(int.from_bytes(f[32:36], "big") - 0x20)
    try:
        v = [int.from_bytes(f[36 + 4 * j:40 + 4 * j], "big") for j in range(6)]
        w = [int.from_bytes(f[60 + 4 * j:64 + 4 * j], "big") for j in range(6)]
        t0 = calendar.timegm((v[0], v[1], v[2], v[3], v[4], v[5], 0, 0, 0)); t1 = calendar.timegm((w[0], w[1], w[2], w[3], w[4], w[5], 0, 0, 0))
    except (ValueError, OverflowError):
        log(addr, "0x30102 zly zakres"); return
    segs = rec_segments(ch, t0, t1) if ch > 0 else []
    log(addr, "0x30102 kanal=%d %s..%s -> %d segmentow" % (ch, time.strftime("%F %T", time.gmtime(t0)), time.strftime("%F %T", time.gmtime(t1)), len(segs)))
    stop = threading.Event(); proc = [None]; run = threading.Event(); run.set()
    def send():
        if not segs or not PB_HEAD:
            return
        lst = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        for i, (name, st, en, sz, path) in enumerate(segs):
            lst.write("file '%s'\n" % path)
            if i == 0 and t0 > st: lst.write("inpoint %d\n" % (t0 - st))
        lst.close()
        try:
            import sdk_ps, sdk_live
            fps = 20.0; h264 = False
            try:
                o = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate,codec_name", "-of", "csv=p=0", segs[0][4]],
                                   capture_output=True, text=True, timeout=10).stdout.strip()
                parts = o.split(",")
                h264 = "h264" in parts
                o = next(x for x in parts if "/" in x)
                a_, b_ = o.split("/"); fps = float(a_) / float(b_) if float(b_) else 20.0
                if not 1 <= fps <= 120: fps = 20.0
            except Exception: pass
            step = int(90000 / fps)
            p = subprocess.Popen([os.environ.get("FFMPEG", "ffmpeg"), "-loglevel", "error", "-readrate", os.environ.get("SDK_PB_RATE", "2"), "-readrate_initial_burst", "10",
                                  "-f", "concat", "-safe", "0", "-i", lst.name, "-t", str(max(1, t1 - t0 + 1)), "-an"]
                                 + (["-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-x265-params", "bframes=0:open-gop=0:repeat-headers=1:log-level=error"] if h264 else ["-c:v", "copy"])
                                 + ["-f", "hevc", "-"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            proc[0] = p
            c.sendall(PB_HEAD); n = 0
            buf = bytearray(); pts = [(t0 * 90000 - 931439196) % (1 << 33)]   # PTS = czas bezwzgledny (wzorzec z rejestratora)
            def flush(final=False):
                nonlocal n
                while len(buf) >= 20472 or (final and buf):
                    while not run.is_set() and not stop.is_set(): run.wait(0.5)
                    if stop.is_set(): return
                    d = bytes(buf[:20472]); del buf[:20472]
                    c.sendall(struct.pack(">II", 8 + len(d), 0x14) + d); n += len(d)
            cur = []
            def emit():
                key = any(((x[0] >> 1) & 0x3f) == 32 for x in cur)
                buf.extend(sdk_ps.frame(cur, pts[0], key)); pts[0] = (pts[0] + step) % (1 << 33)
            for nl in sdk_live.nals(p.stdout.read):
                if stop.is_set(): break
                tp = (nl[0] >> 1) & 0x3f
                if cur and any(((x[0] >> 1) & 0x3f) < 32 for x in cur) and (tp >= 32 or (tp < 32 and nl[2] & 0x80)):
                    emit(); cur = []; flush()
                cur.append(nl)
            if cur and not stop.is_set(): emit()
            if not stop.is_set(): flush(True)
            if not stop.is_set(): c.sendall(struct.pack(">II", 8, 0x15))
            log(addr, "0x30102 koniec odtwarzania (%dB)" % n)
        except OSError: pass
        finally:
            try: proc[0].kill()
            except Exception: pass
            os.unlink(lst.name)
    th = threading.Thread(target=send, daemon=True); th.start()
    c.settimeout(300)
    try:
        while True:
            g = frame(c)
            gc = int.from_bytes(g[12:16], "big")
            if gc == 0x30107: run.clear()
            elif gc == 0x30108: run.set()
            if gc != 0x30109: log(addr, "0x30102 klient cmd 0x%x len=%d%s" % (gc, len(g), " (pauza)" if gc == 0x30107 else " (wznow)" if gc == 0x30108 else ""))
    finally:
        stop.set()
        try: proc[0].kill()
        except Exception: pass


def chan_picfg(ch):
    """Odpowiedz 0x110010 dla kanalu ch (=id kamery): szablon z przechwytu + nazwa kamery; brak kamery -> pusta nazwa."""
    t = REPLAY.get("110010:00000021")
    if not t or ch < 1:
        return None
    try:
        import cams
        c = cams.get_cam(ch)
    except Exception:
        return None
    nm = ((c or {}).get("name") or "").encode("utf-8")[:31] if c and c.get("ip") and c.get("enabled", 1) else b""
    b = bytearray(t)
    b[20:52] = nm.ljust(32, b"\0")
    return bytes(b)


# NET_DVR_PTZControl: [36:40]=dwPTZCommand (ujemne = ~komenda = stop), [40:44]=speed (1-7; 0 przy stopie)
PTZ_DIR = {11: (0, 0, 1), 12: (0, 0, -1),                       # zoom in / out
           21: (0, 1, 0), 22: (0, -1, 0), 23: (-1, 0, 0), 24: (1, 0, 0),   # gora, dol, lewo, prawo
           25: (-1, 1, 0), 26: (1, 1, 0), 27: (-1, -1, 0), 28: (1, -1, 0)}  # skosy
PTZ_SPEED = int(os.environ.get("SDK_PTZ_SPEED", "14"))   # ISAPI +-100 na 1 stopien predkosci SDK (7 -> ~98)
PTZ_INV = os.environ.get("SDK_PTZ_INV", "")              # osie do odwrocenia, np. "x,y"


def ptz_cmd(addr, f):
    ch, a, b = struct.unpack(">Iii", f[32:44])
    cid = _cid(ch - 0x20)
    stop = a < 0 or b == 0
    code = ~a if a < 0 else a
    log(addr, "PTZ kanal=0x%x cam=%s komenda=%d %s speed=%d" % (ch, cid, code, "STOP" if stop else "START", b))
    if not cid:
        return
    try:
        import ptz
        if stop:
            ptz.stop(cid); return
        d = PTZ_DIR.get(code)
        if not d:
            return
        x, y, z = d
        inv = PTZ_INV.split(",")
        x = -x if "x" in inv else x; y = -y if "y" in inv else y; z = -z if "z" in inv else z
        v = max(1, min(7, abs(b))) * PTZ_SPEED
        ptz.move(cid, x * v, y * v, z * v, 10)   # do STOP (lub watchdog 10 s)
    except Exception as e:
        log(addr, "PTZ blad %r" % (e,))


def commands(c, addr, f):
    """Polaczenie komend (ramki 0x63): odpowiedzi dosłownie z przechwytu, wg (cmd, ogon)."""
    c.settimeout(60)
    while True:
        cmd = int.from_bytes(f[12:16], "big")
        key = "%x:%s" % (cmd, f[32:].hex())
        r = REPLAY.get(key)
        how = "exact"
        if cmd == 0x110010 and len(f) >= 36:   # konfiguracja obrazu kanalu (nazwa kanalu @20, 32 B): nazwa z bazy kamer zamiast przechwytu
            r = chan_picfg(_cid(int.from_bytes(f[32:36], "big") - 0x20)) or REPLAY.get(key)
            how = "dynamic"
        if r is None:
            r = REPLAY.get(key)
        if r is None:
            r = BY_CMD.get("%x" % cmd); how = "by-cmd"
        log(addr, "cmd 0x%x len=%d tail=%s -> %s" % (cmd, len(f), f[32:80].hex(),
            ("%s %dB" % (how, len(r))) if r else "BRAK ODPOWIEDZI"))
        if cmd == 0x30000 and STREAM:
            return live_view(c, addr, f)
        if cmd == 0x30102:
            return playback(c, addr, f)
        if cmd == 0x30203 and len(f) >= 44:   # PTZ z Hik-Connect: kanal, x, y (int32 ze znakiem, dzojstik ~ +-25); ponawiane podczas przytrzymania
            ptz_cmd(addr, f)
            c.sendall(struct.pack(">I", 16) + f[4:8] + bytes.fromhex("0000000100000000"))
            f = frame(c); continue
        if cmd == 0x30200 and len(f) >= 44:   # NET_DVR_PTZPreset: [32:36]=kanal, [36:40]=39 goto / 8 set, [40:44]=nr presetu
            ch, op, n = struct.unpack(">Iii", f[32:44])
            cid = _cid(ch - 0x20); ok = False
            try:
                import ptz
                if cid and op in (39, 8):
                    ok = ptz.preset(cid, n, "goto" if op == 39 else "set")["ok"]
            except Exception as e:
                log(addr, "PTZ preset blad %r" % (e,))
            log(addr, "PTZ preset kanal=0x%x cam=%s op=%d nr=%d -> %s" % (ch, cid, op, n, ok))
            c.sendall(struct.pack(">I", 16) + f[4:8] + bytes.fromhex("0000000100000000"))
            f = frame(c); continue
        if cmd == 0x111040:
            file_search(c, addr, f); f = frame(c); continue
        if cmd == 0x117000:
            r = isapi_tunnel(addr, f)
            if r: c.sendall(r)
            f = frame(c); continue
        if cmd == 0x110154 and IPPARA:
            k = SESSKEYS.get(f[32:48])
            if k:
                body = aes_ecb(k, ipara_for_cams())
                r = struct.pack(">I", 16 + len(body)) + secrets.token_bytes(3) + b"\0" + bytes.fromhex("0000000101000000") + body
                log(addr, "0x110154 -> IPPARACFG_V40 %dB (AES kluczem sesji)" % len(r))
            else:
                log(addr, "0x110154: brak klucza sesji dla ogona %s" % f[32:48].hex())
        if r:
            c.sendall(r)
        f = frame(c)


def handle(c, addr):
    c.settimeout(30)
    try:
        f = frame(c)
        if f[16:20] != MAGIC:
            if f[4] == 0x63 and len(f) >= 32:
                return commands(c, addr, f)
            log(addr, "brak magic len=%d hex=%s" % (len(f), f[:64].hex())); return
        if len(f) != 224:
            log(addr, "nieznany pakiet 1 len=%d hex=%s" % (len(f), f[:48].hex())); return
        user = f[36:68].rstrip(b"\x00").decode("utf-8", "replace")
        n, e = der_items(f[84:224])
        chal = secrets.token_hex(16).encode()                # 32 znaki ascii-hex
        sid = secrets.token_bytes(4)
        body = rsa_enc(chal, n, e) + s64_for(user).encode()
        c.sendall(struct.pack(">I", 16 + len(body)) + sid + bytes.fromhex("01000063") + MAGIC + body)
        r = frame(c)
        if len(r) != 84:
            log(addr, "nieznany pakiet 4 len=%d" % len(r)); return
        a, b = r[36:52], r[68:84]
        usr = user.encode()
        ea = hmac.new(chal, usr, hashlib.md5).digest()
        import auth
        acct = auth.get(user) or {}
        pw_ = acct.get("password") or ""
        pd = hashlib.sha256(usr + s64_for(user).encode() + pw_.encode()).hexdigest().encode()
        eb = hmac.new(chal, pd, hashlib.md5).digest()
        ok = bool(acct) and pw_ and hmac.compare_digest(a, ea) and hmac.compare_digest(b, eb)
        log(addr, "login user=%r flags=%s -> %s" % (user, f[20:24].hex(), "OK" if ok else "ODRZUCONE"))
        if not ok:
            return
        SESSKEYS[aes_ecb(chal[:16], bytes(16))] = chal[:16]
        if len(SESSKEYS) > 500: SESSKEYS.pop(next(iter(SESSKEYS)))
        _save_sess()
        out = bytearray(TPL)
        out[76] = n_ipchan()      # liczba kanalow IP = kamery w bazie
        out[4:8] = secrets.token_bytes(4)
        # klient SDK (flaga f[20:24]=00000101) oczekuje id = sid+1685; iVMS (00000001) id = sid
        # ENCRYPT_UserIndexDecrypt (libHCCore): id = sid + 5*S, S po 6 bajtach tokenu f[28:34]
        t = f[28:34]
        S = (t[0] & 0xf0) + (t[1] & 1) + (t[2] & 0xf2) + (t[3] & 3) + (t[4] & 0xf4) + (t[5] & 5)
        delta = 5 * S if f[22] == 1 else 0
        out[16:20] = ((int.from_bytes(sid, "big") + delta) & 0xffffffff).to_bytes(4, "big")
        c.sendall(bytes(out))
        # dalszy ruch (komendy po zalogowaniu) - na razie tylko log
        c.settimeout(120)
        while True:
            d = c.recv(65536)
            if not d:
                break
            log(addr, "po logowaniu rx %dB %s" % (len(d), d[:64].hex()))
    except (EOFError, OSError, ValueError, AssertionError, IndexError) as ex:
        log(addr, "koniec: %r" % ex)
    finally:
        c.close()


def main():
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", PORT)); s.listen(16)
    log("sdk_server nasluchuje :%d user=%s" % (PORT, USER))
    while True:
        c, a = s.accept()
        threading.Thread(target=handle, args=(c, a), daemon=True).start()


if __name__ == "__main__":
    main()
