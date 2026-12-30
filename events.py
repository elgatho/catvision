"""Zdarzenia: cam_stream, cam_ev_record, push_alert, alert_pusher, disk_monitor, MQTT."""
import subprocess, json, threading, time, sys, argparse, hashlib, os, secrets, re, mimetypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from xml.sax.saxutils import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db as _dbm
import conf
import mailer, mqttha
import cams, playback, storage
import camproxy
import isapi_common

# --- alertStream po stronie NVR (GET /ISAPI/Event/notification/alertStream): hikvision_next w HA czyta zdarzenia stad ---
_SUBS = []                       # kolejki aktywnych klientow alertStream
_SUBS_LOCK = threading.Lock()


def alert_xml(cam, etype, state="active", ip="", port="8080"):
    # wiele linii, znaczniki <EventNotificationAlert ...> i </EventNotificationAlert> w osobnych liniach - tak jak prawdziwy NVR;
    # pyHik (HA integracja "hikvision", python-requests) czyta alertStream linia po linii i inaczej nie wykrywa konca zdarzenia
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<EventNotificationAlert version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema">\n'
            f'<ipAddress>{ip or "192.0.2.10"}</ipAddress>\n<portNo>{port}</portNo>\n<protocolType>HTTP</protocolType>\n'
            f'<macAddress>00:00:00:00:00:01</macAddress>\n<dynChannelID>{cam}</dynChannelID>\n<channelID>{cam}</channelID>\n'
            f'<dateTime>{time.strftime("%Y-%m-%dT%H:%M:%S%z")}</dateTime>\n<activePostCount>{1 if state == "active" else 0}</activePostCount>\n'
            f'<eventType>{etype}</eventType>\n<eventState>{state}</eventState>\n<eventDescription>{etype} alarm</eventDescription>\n'
            '</EventNotificationAlert>')


def alert_stream_serve(wfile, ip="", port="80", heartbeat=10.0, stop=lambda: False):
    """Petla odpowiedzi multipart dla jednego klienta alertStream: zdarzenia z push_alert + heartbeat (videoloss inactive jak w prawdziwym NVR).
    Konczy sie przy zerwaniu polaczenia (OSError)."""
    import queue
    q = queue.Queue(maxsize=200)
    with _SUBS_LOCK:
        _SUBS.append(q)
    print("alertStream (NVR) klient podlaczony, aktywnych:", len(_SUBS), flush=True)
    def part(xml):
        b = xml.encode()
        wfile.write(b"--boundary\r\nContent-Type: application/xml; charset=\"UTF-8\"\r\nContent-Length: %d\r\n\r\n" % len(b) + b + b"\r\n"); wfile.flush()
    try:
        part(alert_xml(0, "videoloss", "inactive", ip, port))
        act = {}; last_tx = time.time()
        while not stop():
            try:
                x = q.get(timeout=1.0)
            except queue.Empty:
                x = None
            now = time.time()
            if x:
                m = re.search(r"<channelID>(\d+)</channelID>.*?<eventType>([^<]+)</eventType>\s*<eventState>([^<]+)</eventState>", x, re.S)
                if m:
                    k = (m.group(1), m.group(2))
                    if m.group(3) == "active": act[k] = now
                    else: act.pop(k, None)
                part(x); last_tx = now
            # zdarzenia 'active' sa odnawiane (co ok. 10 s); po 15 s ciszy wysylamy 'inactive', zeby czujnik ruchu w HA zgasl
            for k, t in list(act.items()):
                if now - t > 15:
                    del act[k]; part(alert_xml(int(k[0]), k[1], "inactive", ip, port)); last_tx = now
            if now - last_tx >= heartbeat:
                part(alert_xml(0, "videoloss", "inactive", ip, port)); last_tx = now   # heartbeat
    except OSError:
        pass
    finally:
        with _SUBS_LOCK:
            if q in _SUBS: _SUBS.remove(q)
        print("alertStream (NVR) klient odlaczony, aktywnych:", len(_SUBS), flush=True)


def push_alert(cam, etype, state="active"):
    """Zdarzenie -> klienci alertStream NVR (zawsze) oraz POST do hosta z Event/notification/httpHosts (jesli ustawiony)."""
    with _SUBS_LOCK:
        subs = list(_SUBS)
    for q in subs:
        try: q.put_nowait(alert_xml(cam, etype, state))
        except Exception: pass     # pelna kolejka = wolny klient; pomijamy
    import urllib.request
    h = isapi_common.HTTP_HOST
    if not h.get("ipAddress"):
        return   # push wylaczony (brak ALERT_HOST / httpHosts)
    url = f"http://{h['ipAddress']}:{h['portNo']}{h['url']}"
    xml = alert_xml(cam, etype, state)
    rq = urllib.request.Request(url, data=xml.encode(), method="POST", headers={"Content-Type": "application/xml"})
    try:
        urllib.request.urlopen(rq, timeout=5).read()
    except Exception as e:
        print("push_alert", url, e, flush=True)


def disk_monitor():
    """Wątek: pelny dysk (brak miejsca bez nadpisywania / nadal pelny) i blad zapisu (proba zapisu pliku w REC_DIR) -> zdarzenia diskfull/diskerror (cam 0) w events.db."""
    state = {"diskfull": False, "diskerror": False}
    bad = set()
    while True:
        try:
            full = err = False
            for d in storage.disks():
                try:
                    if storage.enforce(d, delete_oldest=False) and storage.is_full(d):
                        full = True
                except Exception:
                    pass
                st, why = storage.check_disk(d)
                if st != "ok":
                    err = True
                    if d["name"] not in bad:
                        print("disk_monitor: dysk", d["name"], "ERROR:", why, flush=True)
                    bad.add(d["name"])
                elif d["name"] in bad:
                    print("disk_monitor: dysk", d["name"], "OK ponownie", flush=True); bad.discard(d["name"])
            for k, v in (("diskfull", full), ("diskerror", err)):
                if v != state[k]:
                    state[k] = v
                    print("disk_monitor:", k, "ACTIVE" if v else "cleared", flush=True)
                    cam_ev_record(0, k, "active" if v else "inactive")
                elif v:
                    cam_ev_record(0, k, "active")
        except Exception as e:
            print("disk_monitor", e, flush=True)
        time.sleep(30)


def alert_pusher():
    """Wątek: nowe/trwajace zdarzenia z events.db (motion) -> push do HA (start + co 10 s w trakcie trwania)."""
    import sqlite3
    last_sent = {}
    while True:
        time.sleep(1)
        try:
            c = _dbm.connect(os.path.join(playback.REC_DIR, "events.db"))
            rows = c.execute("SELECT id,cam,type,start,end FROM ev WHERE end>? ORDER BY id", (time.time() - 15,)).fetchall()
            c.close()
        except Exception:
            continue
        now = time.time()
        for i, cam, typ, st, en in rows:
            if typ != "motion" or now - en > 6:
                continue
            if now - last_sent.get(i, 0) >= 10:
                last_sent[i] = now
                push_alert(cam, "VMD")
        for k in [k for k, v in last_sent.items() if now - v > 300]:
            last_sent.pop(k, None)


_FWD_EVT = {"vmd": "VMD", "tamperdetection": "tamperdetection", "shelteralarm": "tamperdetection", "linedetection": "linedetection",
            "fielddetection": "fielddetection", "regionentrance": "regionEntrance", "regionexiting": "regionExiting", "videoloss": "videoloss", "pir": "PIR", "facedetection": "facedetection", "scenechangedetection": "scenechangedetection", "facesnap": "faceSnap", "storagedetection": "storageDetection", "badvideo": "badvideo", "videomismatch": "videomismatch"}


_EV_OPEN = {}


def _evdb():
    import sqlite3
    c = _dbm.connect(os.path.join(playback.REC_DIR, "events.db"))
    c.execute("CREATE TABLE IF NOT EXISTS ev(id INTEGER PRIMARY KEY, cam INTEGER, type TEXT, start REAL, end REAL, target_type TEXT DEFAULT '')")
    try: c.execute("ALTER TABLE ev ADD COLUMN target_type TEXT DEFAULT ''")
    except sqlite3.OperationalError: pass
    c.execute("CREATE TABLE IF NOT EXISTS src(cam INTEGER PRIMARY KEY, ts REAL)")
    return c


EV_MAX_S = float(os.environ.get("EV_MAX_S", "300"))          # maks. czas jednego zdarzenia (0 = bez limitu)
EV_COOLDOWN_S = float(os.environ.get("EV_COOLDOWN_S", "120"))  # po osiagnieciu limitu ignorujemy kolejne 'active' tego typu
EV_GAP_S = float(os.environ.get("EV_GAP_S", "30"))   # przerwa miedzy 'active' bez 'inactive', po ktorej zdarzenie uznajemy za zakonczone
_EV_META = {}    # (cam, typ) -> [start, odnowienia, ostatnie active]
_EV_MUTE = {}    # (cam, typ) -> do kiedy ignorowac 'active'


def parse_target_type(xml):
    """Typ celu detekcji z alertu kamery ('human'/'vehicle'/'basic'):
    - kamera 4 (I91DM): <targetType>vehicle</targetType> na poziomie glownym
    - kamera 1 (DS-2CD2386G2): <detectionTarget>human</detectionTarget> w DetectionRegionEntry
    Brak celu = 'basic'."""
    tt = (re.search(r"<targetType>([^<]+)</targetType>", xml) or [None, ""])[1]
    if not tt:
        tt = (re.search(r"<detectionTarget>([^<]+)</detectionTarget>", xml) or [None, ""])[1]
    return (tt or "basic").strip().lower()


def cam_ev_record(cid, et, state, target_type=None):
    """Zdarzenie z kamery -> events.db (podstawa nagrywania/capture); heartbeat src.ts informuje motion.py, ze FFmpeg nie jest potrzebny.
    Zdarzenie trwa maks. EV_MAX_S: kamera zglaszajaca ruch bez przerwy (np. bez 'inactive') trzymala by segmenty dobami.
    target_type: 'human', 'vehicle' lub 'basic' gdy kamera nie zgłasza celu detekcji."""
    now = time.time(); typ = {"vmd": "vmd"}.get(et, et)
    tt = (target_type or "basic").strip().lower()
    try:
        c = _evdb()
        c.execute("INSERT OR REPLACE INTO src(cam,ts) VALUES(?,?)", (cid, now))
        k = (cid, typ)
        if state == "active":
            if now < _EV_MUTE.get(k, 0):
                c.commit(); c.close(); return
            i = _EV_OPEN.get(k)
            m0 = _EV_META.get(k)
            if i and m0 and now - m0[2] > EV_GAP_S:
                # kamera nie wyslala 'inactive' (np. tylko pojedyncze 'active'): stare zdarzenie konczy sie na ostatnim 'active'
                # (basic nie nadpisuje wczesniej wykrytego typu celu - jak przy odnowieniach)
                if tt != "basic":
                    c.execute("UPDATE ev SET end=?, target_type=? WHERE id=?", (m0[2] + 10, tt, i))
                else:
                    c.execute("UPDATE ev SET end=? WHERE id=?", (m0[2] + 10, i))
                _EV_OPEN.pop(k, None); _EV_META.pop(k, None)
                print(f"zdarzenie kamera {cid} {typ} zakonczone bez 'inactive' po {m0[2] - m0[0]:.0f} s (odnowien: {m0[1]}); nowe po przerwie {now - m0[2]:.0f} s", flush=True)
                i = None
            if i:
                m = _EV_META.setdefault(k, [now, 0, now]); m[1] += 1; m[2] = now
                # zachowaj wykryty typ celu (human/vehicle) przez caly czas trwania zdarzenia:
                # jesli nowy alert nie ma typu (basic), nie nadpisuj wczesniej wykrytego typu
                cut = bool(EV_MAX_S) and now - m[0] >= EV_MAX_S
                end = now if cut else now + 10
                if tt != "basic":
                    c.execute("UPDATE ev SET end=?, target_type=? WHERE id=?", (end, tt, i))
                else:
                    c.execute("UPDATE ev SET end=? WHERE id=?", (end, i))
                if cut:
                    _EV_OPEN.pop(k, None); _EV_META.pop(k, None)
                    _EV_MUTE[k] = now + EV_COOLDOWN_S
                    print(f"zdarzenie kamera {cid} {typ} uciete po {now - m[0]:.0f} s (odnowien: {m[1]}, kamera nie wysyla 'inactive'); "
                          f"kolejne ignorowane {EV_COOLDOWN_S:.0f} s", flush=True)
            else:
                _EV_OPEN[k] = c.execute("INSERT INTO ev(cam,type,start,end,target_type) VALUES(?,?,?,?,?)", (cid, typ, now, now + 10, tt)).lastrowid
                _EV_META[k] = [now, 0, now]
        elif k in _EV_OPEN:
            m = _EV_META.pop(k, [now, 0, now])
            if tt != "basic":
                c.execute("UPDATE ev SET end=?, target_type=? WHERE id=?", (now, tt, _EV_OPEN.pop(k)))
            else:
                c.execute("UPDATE ev SET end=? WHERE id=?", (now, _EV_OPEN.pop(k)))
            if now - m[0] >= 60: print(f"zdarzenie kamera {cid} {typ} zakonczone po {now - m[0]:.0f} s (odnowien: {m[1]})", flush=True)
        c.commit(); c.close()
    except Exception as e:
        print("cam_ev_record", e, flush=True)


def cam_ev_close_all(cid):
    """Utrata strumienia zdarzen kamery -> zamykamy otwarte zdarzenia (inaczej 'active' wisi do restartu)."""
    for k in [k for k in _EV_OPEN if k[0] == cid]:
        try:
            c = _evdb(); c.execute("UPDATE ev SET end=? WHERE id=?", (time.time(), _EV_OPEN.pop(k))); c.commit(); c.close()
            m = _EV_META.pop(k, None)
            print(f"zdarzenie kamera {cid} {k[1]} zamkniete (utrata strumienia zdarzen, {time.time() - m[0]:.0f} s)" if m else f"zdarzenie kamera {cid} {k[1]} zamkniete", flush=True)
        except Exception as e: print("cam_ev_close_all", e, flush=True)


FACE_KEEP_DAYS = float(os.environ.get("FACE_KEEP_DAYS", "14"))


def _take_image(buf):
    """Wycina z bufora multipart pierwsza kompletna czesc image/* (wg Content-Length). Zwraca (nowy_bufor, bajty|None)."""
    i = buf.find(b"Content-Type: image/")
    if i < 0:
        if len(buf) > 200000: buf = buf[-4096:]            # bez obrazu - nie rosnij w nieskonczonosc
        return buf, None
    m = re.search(rb"Content-Length: ?(\d+)\r?\n(?:[^\r\n]+\r?\n)*?\r?\n", buf[i:i + 600], re.S)
    if not m:
        return buf, None
    n = int(m.group(1)); a = i + m.end()
    if len(buf) < a + n:
        return buf, None                                   # jeszcze niekompletny
    return buf[:i] + buf[a + n:], buf[a:a + n]


def _faces_db():
    c = _evdb()
    c.execute("CREATE TABLE IF NOT EXISTS faces(id INTEGER PRIMARY KEY, cam INTEGER, ts REAL, path TEXT, ev_type TEXT)")
    c.execute("CREATE INDEX IF NOT EXISTS faces_cam_ts ON faces(cam,ts)")
    return c


def face_save(cid, jpg, et="facesnap"):
    """Zapis zrzutu twarzy: <REC_DIR>/snapshots/faces/cam<N>/<ts>.jpg + wiersz w events.db.faces."""
    if len(jpg) < 500 or jpg[:2] != b"\xff\xd8":
        return
    now = time.time(); d = os.path.join(playback.REC_DIR, "snapshots", "faces", "cam%d" % cid)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, time.strftime("%Y%m%d_%H%M%S", time.localtime(now)) + "_%03d.jpg" % int(now % 1 * 1000))
    with open(p, "wb") as f: f.write(jpg)
    c = _faces_db(); c.execute("INSERT INTO faces(cam,ts,path,ev_type) VALUES(?,?,?,?)", (cid, now, p, et)); c.commit(); c.close()
    print("face", cid, os.path.basename(p), len(jpg), flush=True)


def faces_prune():
    """Retencja zrzutow twarzy (FACE_KEEP_DAYS, 0 = bez limitu)."""
    if not FACE_KEEP_DAYS: return
    c = _faces_db()
    for i, p in c.execute("SELECT id,path FROM faces WHERE ts<?", (time.time() - FACE_KEEP_DAYS * 86400,)).fetchall():
        try: os.remove(p)
        except FileNotFoundError: pass
        c.execute("DELETE FROM faces WHERE id=?", (i,))
    c.commit(); c.close()


def faces_loop():
    while True:
        try: faces_prune()
        except Exception as e: print("faces_prune", e, flush=True)
        time.sleep(3600)


def cam_stream(cid):
    """Jedno polaczenie do Event/notification/alertStream kamery; aktywne zdarzenia -> push_alert(kanal=cid). Zwraca przy bledzie/rozlaczeniu."""
    import urllib.request, urllib.error
    c = cams.get_cam(int(cid))
    if not c or not c.get("ip") or not c.get("password") or cams.auth_blocked(cid):
        return
    base = f"http://{c['ip']}"
    pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    pm.add_password(None, base, c.get("user") or "", c.get("password") or "")
    op = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(pm), urllib.request.HTTPBasicAuthHandler(pm))
    try:
        r = op.open(base + "/ISAPI/Event/notification/alertStream", timeout=60)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            cams.auth_fail(cid, "alertStream 401")
        print("alertStream", cid, "HTTP", e.code, e.read()[:200], flush=True)
        # domofon: 500 zwykle = zajety slot po restarcie -> ponow szybko; reszta kamer 10 min
        # (_SEEN bywa puste tuz po starcie, wiec 500 = zawsze szybki retry; inne kody 10 min)
        _STREAM_WAIT[int(cid)] = time.time() + (30 if e.code == 500 else 600)
        return
    cams.auth_ok(cid)
    print("alertStream cam", cid, "polaczony", flush=True)
    buf = b""; face_ts = 0.0; face_et = "facesnap"
    ct = r.headers.get("Content-Type", "")
    if "xml" in ct and "boundary" not in ct and r.status == 200:
        pass
    while True:
        chunk = r.read1(4096) if hasattr(r, "read1") else r.read(4096)
        if not chunk:
            return
        buf += chunk
        while True:
            buf, img = _take_image(buf)
            if img is None:
                break
            if time.time() - face_ts < 15:
                try: face_save(int(cid), img, face_et)
                except Exception as e: print("face_save", e, flush=True)
        while b'"eventType"' in buf:     # domofon/ACS: czesci multipart z JSON (nie XML)
            i = buf.find(b"{")
            if i < 0:
                break
            txt = buf[i:].decode("utf-8", "ignore")
            try:
                jo, e = json.JSONDecoder().raw_decode(txt)
            except ValueError:
                if len(buf) > 65536: buf = b""
                break
            buf = buf[i + len(txt[:e].encode()):]
            _sample(int(cid), txt[:e])
            if isinstance(jo, dict) and jo.get("eventType") == "AccessControllerEvent":
                a_ = jo.get("AccessControllerEvent") or {}
                try:
                    import intercom
                    intercom.raw_log(int(cid), "alert", txt[:e])
                    intercom.on_acs(int(cid), a_.get("majorEventType"), a_.get("subEventType"), a_.get("doorNo"), jo)
                except Exception as ex_: print("intercom on_acs", ex_, flush=True)
            elif isinstance(jo, dict) and jo.get("eventType"):
                try:
                    import intercom
                    if jo.get("eventType") not in ("heartBeat", "videoloss"): intercom.raw_log(int(cid), "alert", txt[:e])
                except Exception as ex_: print("intercom raw", ex_, flush=True)
                cam_ev_record(int(cid), "hb", "inactive")
        while True:
            a = buf.find(b"<EventNotificationAlert")
            b = buf.find(b"</EventNotificationAlert>")
            if a < 0 or b < 0 or b < a:
                if a < 0 and len(buf) > 65536:
                    buf = b""
                break
            xml = buf[a:b + 25].decode("utf-8", "replace")
            buf = buf[b + 25:]
            _sample(int(cid), xml)
            et = (re.search(r"<eventType>([^<]+)</eventType>", xml) or [None, ""])[1].strip().lower()
            if et not in ("heartbeat", "videoloss", "vmd", ""):
                try:
                    import intercom
                    if int(cid) in intercom._SEEN: intercom.raw_log(int(cid), "alert", xml)
                except Exception as ex_: print("intercom raw", ex_, flush=True)
            st = (re.search(r"<eventState>([^<]+)</eventState>", xml) or [None, "active"])[1].strip().lower()
            if et == "duration":
                et = (re.search(r"<relationEvent>([^<]+)</relationEvent>", xml) or [None, ""])[1].strip().lower()
            t = _FWD_EVT.get(et)
            if et in ("facedetection", "facesnap", "facecapture"):
                face_ts, face_et = time.time(), et
            tt = parse_target_type(xml)
            if et in _FWD_EVT:
                cam_ev_record(int(cid), et, st, target_type=tt)
            elif et:
                cam_ev_record(int(cid), "hb", "inactive")      # heartbeat/inne - tylko odnawia src.ts
            if t:
                mqttha.event(int(cid), t, st)
            if t and st == "active":
                print("cam event", cid, et, tt, flush=True)
                push_alert(int(cid), t)


_STREAM_WAIT = {}
ALERT_SAMPLES = {}      # (kamera, typ, stan, cel) -> (ts, surowa tresc) - ostatni przyklad kazdego rodzaju, do pakietu debug


def _sample(cid, raw):
    def f(tag):
        m = re.search(r'[<"]%s(?:>|"\s*:\s*")([^<"]*)' % tag, raw)
        return m.group(1).strip().lower() if m else ""
    k = (cid, f("eventType"), f("eventState"), f("targetType") or f("detectionTarget"))
    if k in ALERT_SAMPLES or len(ALERT_SAMPLES) < 200:
        ALERT_SAMPLES[k] = (time.time(), raw[:6000])


def image_loop(snapshot):
    """Watek: nowe zdarzenia (events.db) -> obraz+czas do HA (mqtt, retain); max 1 publikacja / 10 s / kamere; dla twarzy zrzut twarzy."""
    last = None; seen = {}
    while True:
        time.sleep(3)
        try:
            c = _evdb()
            if last is None:
                last = c.execute("SELECT COALESCE(MAX(id),0) FROM ev").fetchone()[0]
            rows = c.execute("SELECT id,cam,type,start FROM ev WHERE id>? AND type NOT IN ('hb','diskfull','diskerror') AND cam>0 ORDER BY id", (last,)).fetchall()
            last = max([last] + [r[0] for r in c.execute("SELECT id FROM ev WHERE id>?", (last,))])
            c.close()
            for _, cam, typ, st in rows:
                if time.time() - seen.get(cam, 0) < 10:
                    continue
                seen[cam] = time.time(); jpg = None
                if typ in ("facedetection", "facesnap", "facecapture"):
                    try:
                        fc = _faces_db(); r0 = fc.execute("SELECT path FROM faces WHERE cam=? AND ts>=? ORDER BY ts DESC LIMIT 1", (cam, st - 2)).fetchone(); fc.close()
                        if r0: jpg = open(r0[0], "rb").read()
                    except Exception: jpg = None
                if not jpg:
                    try: jpg = snapshot(int(cam) * 100 + 1)
                    except Exception: jpg = None
                mqttha.last_event(int(cam), typ, st, jpg)
                print("ha image cam", cam, typ, len(jpg or b""), flush=True)
        except Exception as ex:
            print("image_loop", ex, flush=True)


def _state_collect():
    import poc_api
    st = json.loads(poc_api.status_json()); rs = json.loads(poc_api.resources_json())
    ds, dd = storage.disks(), {}
    for d in ds:
        total, free, used = storage.usage(d)
        s, why = storage.disk_state(d["name"])
        if s == "ok" and storage.is_full(d):
            s = "full"
        dd[d["name"]] = {"used_pct": round(100 - free * 100 / total, 1) if total else 0, "free_gb": round(free / 1024 ** 3, 1), "state": s, "reason": why}
    cpu = sum(v["cpu"] for v in rs["svc"].values())
    conn = {c["id"]: bool(c["enabled"]) and c["rec_age"] is not None and c["rec_age"] < 120 for c in st["cams"] if c.get("ip")}
    nvr = {"cpu": round(cpu, 1), "ram_mb": round(sum(v["rss"] for v in rs["svc"].values()) / 1048576), "uptime_h": round(st["uptime"] / 3600, 1),
           "version": os.environ.get("NVR_BUILD", "?"), "recording": sum(1 for c in st["cams"] if c["enabled"] and c["rec_age"] is not None and c["rec_age"] < 120)}
    return ds, [c for c in st["cams"] if c.get("ip")], nvr, dd, conn


def state_loop():
    """Co 60 s: stan NVR/dyskow/kamer -> HA (mqtt)."""
    ann = 0
    while True:
        time.sleep(60)
        try:
            ds, cl, nvr, dd, conn = _state_collect()
            if time.time() - ann > 600:
                mqttha.state_discovery(ds, cl); ann = time.time(); time.sleep(2)
            mqttha.state_publish(nvr, dd, conn)
        except Exception as ex:
            print("state_loop", ex, flush=True)


def mqtt_purge_cam(cid):
    """Usuwa encje kamery z HA: znane topiki + ponowne wygenerowanie konfiguracji w trybie 'pusta' (sprzatanie encji sprzed sledzenia)."""
    cid = int(cid)
    n = mqttha.purge(cid)
    c = cams.get_cam(cid)
    if not c: return n
    nm = c.get("name") or f"cam{cid}"
    mqttha._PURGING.add(cid)
    try:
        mqttha.discovery(cid, nm, list(camproxy.EVT_TYPES))
        mqttha.problem_discovery(cid, nm)
        mqttha.image_discovery(cid, nm)
        mqttha.state_discovery([], [c])
        for k in ("up", "down", "left", "right", "stop"):      # PTZ (stale retained z wersji bez sledzenia topikow)
            mqttha.publish(f"homeassistant/button/catvision_{cid}_ptz_{k}/config", "", True)
        mqttha.publish(f"homeassistant/select/catvision_{cid}_ptz_preset/config", "", True)
    except Exception as ex:
        print("mqtt_purge_cam", cid, ex, flush=True)
    finally:
        mqttha._PURGING.discard(cid)
    return n


def mqtt_announce():
    for c in cams.list_cams():
        if not c.get("enabled", True):
            mqtt_purge_cam(c["id"]); continue
        if c.get("ip"):
            mqttha.discovery(c["id"], c.get("name") or f"cam{c['id']}", camproxy.cam_event_types(c["id"]))
            mqttha.problem_discovery(c["id"], c.get("name") or f"cam{c['id']}")
            mqttha.image_discovery(c["id"], c.get("name") or f"cam{c['id']}")
    mqtt_problems()
    try:
        import intercom; intercom.announce()
    except Exception as ex:
        print('intercom announce', ex, flush=True)


def mqtt_problems():
    try:
        bl = {int(k) for k, v in cams.auth_list().items() if v["blocked_until"] > time.time()}
        for c in cams.list_cams():
            if c.get("ip") and c.get("enabled", True):
                mqttha.problem(c["id"], c["id"] in bl)
    except Exception as e:
        print("mqtt_problems", e, flush=True)


def mqtt_refresh():
    n = 0
    while True:
        time.sleep(30)
        n += 1
        if n % 20 == 0:
            mqtt_announce()
        else:
            mqtt_problems()


def stall_watch():
    """recorder zgłasza brak przyrostu segmentu (cam_stall) -> zdarzenie videoloss (events.db + HA)."""
    cur = set()
    while True:
        time.sleep(10)
        try:
            en = {c["id"] for c in cams.list_cams() if c.get("enabled", True)}
            now = {x for x in cams.stall_list() if int(x) in en}   # kamera wylaczona = brak zdarzen (videoloss tez)
            for cid in now - cur:
                print("videoloss: cam", cid, "brak strumienia >60 s", flush=True)
                cam_ev_record(cid, "videoloss", "active")
                try: push_alert(cid, "videoloss", "active")
                except Exception as e: print("push_alert videoloss", e, flush=True)
            for cid in cur - now:
                cam_ev_record(cid, "videoloss", "inactive")
                try: push_alert(cid, "videoloss", "inactive")
                except Exception as e: print("push_alert videoloss", e, flush=True)
            cur = now
        except Exception as e:
            print("stall_watch", e, flush=True)


def _stream_run(cid):
    try: cam_stream(cid)
    finally: cam_ev_close_all(cid)


def cam_stream_manager():
    """Utrzymuje watek alertStream per kamera (ponawia po rozlaczeniu)."""
    ths = {}
    while True:
        for c in cams.list_cams():
            cid = c["id"]
            t = ths.get(cid)
            if c.get("enabled", True) and c.get("ip") and (t is None or not t.is_alive()) and time.time() >= _STREAM_WAIT.get(cid, 0):
                _STREAM_WAIT[cid] = time.time() + 5
                import threading
                t = threading.Thread(target=_stream_run, args=(cid,), daemon=True)
                ths[cid] = t
                t.start()
        time.sleep(5)
