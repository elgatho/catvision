"""Magazyn kamer (SQLite) i generatory XML dla ISAPI: InputProxy / StreamingProxy / Streaming."""
import os, sqlite3, re, time, json
import db as _dbm
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

DB = os.environ.get("NVR_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "nvr.db"))
NS = 'xmlns="http://www.hikvision.com/ver20/XMLSchema" version="2.0"'
MAX_CH = 16


def db():
    c = _dbm.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS cameras(
        id INTEGER PRIMARY KEY, name TEXT, ip TEXT, port INTEGER DEFAULT 554,
        user TEXT DEFAULT '', password TEXT DEFAULT '',
        rtsp_main TEXT DEFAULT '', rtsp_sub TEXT DEFAULT '', enabled INTEGER DEFAULT 1)""")
    try:
        c.execute("ALTER TABLE cameras ADD COLUMN proto TEXT DEFAULT ''")
    except sqlite3.OperationalError:
        pass
    return c


# ---------- wspolny backoff po 401 (wszystkie procesy: isapi, relay, recorder, motion) ----------
def _auth_db():
    c = _dbm.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS cam_auth(cam INTEGER PRIMARY KEY, fails INTEGER, blocked_until REAL, last_err TEXT)")
    return c


def auth_blocked(cid):
    """Do kiedy kamera jest zablokowana po 401 (0/False gdy nie)."""
    try:
        with _auth_db() as c:
            r = c.execute("SELECT blocked_until FROM cam_auth WHERE cam=?", (int(cid),)).fetchone()
        return bool(r and r[0] and time.time() < r[0])
    except Exception:
        return False


def auth_fail(cid, err="401"):
    """1. blad 10 min, kolejne 30 min."""
    with _auth_db() as c:
        r = c.execute("SELECT fails FROM cam_auth WHERE cam=?", (int(cid),)).fetchone()
        n = (r[0] if r else 0) + 1
        c.execute("INSERT OR REPLACE INTO cam_auth(cam,fails,blocked_until,last_err) VALUES(?,?,?,?)",
                  (int(cid), n, time.time() + (600 if n == 1 else 1800), str(err)[:200]))
    return n


def auth_ok(cid):
    try:
        with _auth_db() as c:
            if c.execute("SELECT 1 FROM cam_auth WHERE cam=?", (int(cid),)).fetchone():
                c.execute("DELETE FROM cam_auth WHERE cam=?", (int(cid),))
    except Exception:
        pass


def auth_list():
    with _auth_db() as c:
        return {str(r[0]): {"fails": r[1], "blocked_until": r[2], "last_err": r[3]}
                for r in c.execute("SELECT cam,fails,blocked_until,last_err FROM cam_auth")}


def _sens_db():
    c = _dbm.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS cam_sens(cam INTEGER PRIMARY KEY, level INTEGER)")
    return c


def sens_set(cid, level):
    """Czulosc ruchu 0..100 z panelu (motionDetection sensitivityLevel) - uzywana przez motion.py."""
    with _sens_db() as c:
        c.execute("INSERT OR REPLACE INTO cam_sens(cam,level) VALUES(?,?)", (int(cid), max(0, min(100, int(level)))))


def sens_get(cid):
    with _sens_db() as c:
        r = c.execute("SELECT level FROM cam_sens WHERE cam=?", (int(cid),)).fetchone()
    return r[0] if r else None


def sens_thr(cid, default):
    """Prog scene-score: sens 0 -> 0.05, 100 -> ~0.004; brak ustawienia -> default."""
    lv = sens_get(cid)
    return default if lv is None else max(0.004, 0.05 - lv * 0.00046)


def _grid_db():
    c = _dbm.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS cam_grid(cam INTEGER PRIMARY KEY, grid TEXT)")
    return c


def grid_set(cid, grid):
    """gridMap z panelu: 18 wierszy x 6 znakow hex (108 znakow) lub 15 wierszy x 6 znakow hex (90 znakow, starsze modele)."""
    grid = (grid or "").strip().lower()
    with _grid_db() as c:
        if re.fullmatch(r"[0-9a-f]{90}", grid) or re.fullmatch(r"[0-9a-f]{108}", grid):
            c.execute("INSERT OR REPLACE INTO cam_grid(cam,grid) VALUES(?,?)", (int(cid), grid))
        else:
            c.execute("DELETE FROM cam_grid WHERE cam=?", (int(cid),))


def grid_get(cid):
    with _grid_db() as c:
        r = c.execute("SELECT grid FROM cam_grid WHERE cam=?", (int(cid),)).fetchone()
    return r[0] if r else None


def grid_cells(grid):
    """-> lista wierszy po 22 wartosci 0/1. Obsluguje 108 znakow (18 wierszy) i 90 znakow (15 wierszy, starsze modele)."""
    grid = (grid or "").strip().lower()
    rows = len(grid) // 6   # 18 dla 108, 15 dla 90
    return [[(int(grid[r * 6:(r + 1) * 6], 16) >> (23 - x)) & 1 for x in range(22)] for r in range(rows)]


def _stall_db():
    c = _dbm.connect(DB)
    c.execute("CREATE TABLE IF NOT EXISTS cam_stall(cam INTEGER PRIMARY KEY, since REAL)")
    return c


def restart_log(cid):
    """recorder: restart ffmpeg po zastoju zapisu (do licznika w System > Overview)."""
    with _stall_db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS rec_restart(cam INTEGER, ts REAL)")
        c.execute("INSERT INTO rec_restart(cam,ts) VALUES(?,?)", (int(cid), time.time()))
        c.execute("DELETE FROM rec_restart WHERE ts<?", (time.time() - 30 * 86400,))


def restart_counts():
    """{cam: [liczba w 24 h, w 1 h]}"""
    with _stall_db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS rec_restart(cam INTEGER, ts REAL)")
        n = time.time()
        return {r[0]: [r[1], r[2] or 0] for r in c.execute("SELECT cam,COUNT(*),SUM(ts>?) FROM rec_restart WHERE ts>? GROUP BY cam", (n - 3600, n - 86400))}


def stall_set(cid, on):
    """recorder: brak przyrostu segmentu >60 s -> on; wznowienie -> off."""
    with _stall_db() as c:
        if on:
            c.execute("INSERT OR IGNORE INTO cam_stall(cam,since) VALUES(?,?)", (int(cid), time.time()))
        else:
            c.execute("DELETE FROM cam_stall WHERE cam=?", (int(cid),))


STALL_MIN_AGE = 90   # s: pojedynczy zastoj (ffmpeg/NFS) naprawiany restartem to nie utrata obrazu


def stall_list(min_age=STALL_MIN_AGE):
    """Kamery z zastojem nagrywania trwajacym >= min_age s (liczony od wykrycia, restart ffmpeg juz nie pomogl)."""
    with _stall_db() as c:
        return {r[0] for r in c.execute("SELECT cam FROM cam_stall WHERE since<=?", (time.time() - min_age,))}


_NAME_FAIL = {}   # id -> czas ostatniej nieudanej proby


def _device_name(ip, user, password):
    """Nazwa urzadzenia z samej kamery (ISAPI System/deviceInfo -> deviceName), jak robi to prawdziwy NVR."""
    import urllib.request
    pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    pm.add_password(None, f"http://{ip}/", user, password)
    op = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(pm), urllib.request.HTTPBasicAuthHandler(pm))
    try:
        x = op.open(f"http://{ip}/ISAPI/System/deviceInfo", timeout=3).read().decode(errors="replace")
    except Exception:
        return ""
    m = re.search(r"<deviceName>([^<]*)</deviceName>", x)
    return m.group(1).strip() if m else ""


_DEVINFO = {}   # id -> (czas, {"model":..,"firmware":..}); odswiezane w tle, zeby /poc/status nie czekal na kamery
_DEVINFO_BUSY = set()


def _fetch_devinfo(cid, ip, user, password):
    import urllib.request, time
    try:
        pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        pm.add_password(None, f"http://{ip}/", user, password)
        op = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(pm), urllib.request.HTTPBasicAuthHandler(pm))
        x = op.open(f"http://{ip}/ISAPI/System/deviceInfo", timeout=4).read().decode(errors="replace")
        g = lambda t: (re.search(r"<%s>([^<]*)</%s>" % (t, t), x) or [None, ""])[1].strip()
        fw = g("firmwareVersion") + (" " + g("firmwareReleasedDate") if g("firmwareReleasedDate") else "")
        _DEVINFO[cid] = (time.time(), {"model": g("model"), "firmware": fw.strip()})
    except Exception:
        _DEVINFO[cid] = (time.time() - 3000, _DEVINFO.get(cid, (0, {}))[1])   # ponowna proba za ~10 min
    finally:
        _DEVINFO_BUSY.discard(cid)


def device_info(d):
    """Model + firmware kamery (z cache; pierwsze wywolanie odpala pobranie w tle)."""
    import time, threading
    cid = d["id"]
    ts, info = _DEVINFO.get(cid, (0, {}))
    if d.get("ip") and d.get("user") and time.time() - ts > 3600 and cid not in _DEVINFO_BUSY:
        _DEVINFO_BUSY.add(cid)
        threading.Thread(target=_fetch_devinfo, args=(cid, d["ip"], d["user"], d.get("password") or ""), daemon=True).start()
    return info


def _resolve(d):
    """Domyslna nazwa 'Camera N' -> nazwa pobrana z kamery (zapisywana w bazie)."""
    import time
    if d and d.get("ip") and d.get("user") and re.fullmatch(r"(Camera \d+)?", d.get("name") or "") \
            and time.time() - _NAME_FAIL.get(d["id"], 0) > 60:
        n = _device_name(d["ip"], d["user"], d.get("password") or "")
        if n:
            with db() as c:
                c.execute("UPDATE cameras SET name=? WHERE id=?", (n, d["id"]))
            d["name"] = n
        else:
            _NAME_FAIL[d["id"]] = time.time()
    return d


def list_cams():
    with db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM cameras ORDER BY id").fetchall()]
    return [_resolve(d) for d in rows]   # _resolve pisze do bazy (nazwa z kamery) - nie wolno trzymac otwartego kursora SELECT


def get_cam(cid):
    with db() as c:
        r = c.execute("SELECT * FROM cameras WHERE id=?", (cid,)).fetchall()
    return _resolve(dict(r[0])) if r else None


# ---------- Custom protocols (ISAPI/ContentMgmt/InputProxy/customProtocols) ----------
CUSTOM_N = 16
ANY_CUSTOM = "Any Custom Protocol  IP Camera"   # dwie spacje - tak szuka panel
_CP_CAP = {"pro": "RTSP", "mode": "auto,tcp,udp"}


def _cp_file():
    return os.path.join(os.path.dirname(os.path.abspath(DB)), "custom_protocols.json")


def cp_load():
    import json
    try:
        return json.load(open(_cp_file()))
    except (OSError, ValueError):
        return {}


def _cp_stream(d):
    return {"enable": d.get("enable", "false"), "pro": d.get("pro") or "RTSP", "mode": d.get("mode") or "auto",
            "port": str(d.get("port") or "554"), "path": d.get("path") or ""}


def cp_get(n):
    d = cp_load().get(str(n)) or {}
    st = d.get("streams") or [{}, {}]
    return {"name": d.get("name", ""), "streams": [_cp_stream(st[0]), _cp_stream(st[1] if len(st) > 1 else {})]}


def cp_by_name(name):
    for k, v in cp_load().items():
        if v.get("name") and v["name"] == name:
            return cp_get(k)
    return None


def cp_xml(n):
    c = cp_get(n)
    st = "".join(f"<streaming><enableStream>{s['enable']}</enableStream><streamProType>{escape(s['pro'])}</streamProType>"
                 f"<streamTransMode>{escape(s['mode'])}</streamTransMode><streamPort>{escape(s['port'])}</streamPort>"
                 f"<streamPath>{escape(s['path'])}</streamPath></streaming>" for s in c["streams"])
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<CustomProtocol {NS}><id>{n}</id>'
            f'<protocalName>{escape(c["name"])}</protocalName>{st}</CustomProtocol>')   # "protocalName" - pisownia panelu


def cp_list_xml():
    body = "".join(f"<customProtocol><id>{i}</id><protocalName>{escape(cp_get(i)['name'])}</protocalName>"
                   f"<streamPort>{escape(cp_get(i)['streams'][0]['port'])}</streamPort></customProtocol>"
                   for i in range(1, CUSTOM_N + 1))
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<CustomProtocolList {NS}>{body}</CustomProtocolList>'


def cp_cap_xml(n):
    one = ('<streaming><enableStream opt="true,false" min="1" max="65535">true</enableStream>'
           f'<streamProType opt="{_CP_CAP["pro"]}">RTSP</streamProType><streamTransMode opt="{_CP_CAP["mode"]}">auto</streamTransMode>'
           '<streamPort min="1" max="65535">554</streamPort><streamPath min="0" max="128"></streamPath></streaming>')
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<CustomProtocolCap {NS}><protocalName min="0" max="32"/>{one}{one}</CustomProtocolCap>'


def cp_put(n, xml):
    import json
    r = ET.fromstring(_strip_ns(xml))
    name = (r.findtext("protocalName") or "").strip()
    sts = []
    for s in r.findall("streaming")[:2]:
        sts.append({"enable": (s.findtext("enableStream") or "false").strip().lower(), "pro": (s.findtext("streamProType") or "RTSP").strip(),
                    "mode": (s.findtext("streamTransMode") or "auto").strip(), "port": (s.findtext("streamPort") or "554").strip(),
                    "path": (s.findtext("streamPath") or "").strip()})
    while len(sts) < 2:
        sts.append({})
    d = cp_load()
    d[str(n)] = {"name": name, "streams": sts}
    tmp = _cp_file() + ".tmp"
    json.dump(d, open(tmp, "w"))
    os.replace(tmp, _cp_file())


def cp_source_support():
    """Wpisy MediaDeviceSource dla nazwanych protokolow wlasnych (panel rozpoznaje je po MediaDeviceModel)."""
    return "".join(f"<MediaDeviceSource><MediaDeviceMfgr>{escape(v['name'])}</MediaDeviceMfgr><MediaDeviceMgmtMode>simple</MediaDeviceMgmtMode>"
                   f"<MediaDeviceModel>{ANY_CUSTOM}</MediaDeviceModel></MediaDeviceSource>"
                   for v in (cp_get(k) for k in range(1, CUSTOM_N + 1)) if v["name"])


def rtsp_url(c, n):
    """Adres RTSP kanalu n (=id*100+strumien). ONVIF: sciezka z panelu (pelny rtsp:// albo sama sciezka), inaczej schemat Hikvision."""
    from urllib.parse import quote
    p = (c.get("rtsp_sub") if n % 100 == 2 else c.get("rtsp_main")) or ""
    cred = f"{quote(c['user'], safe='')}:{quote(c['password'], safe='')}@"
    if (c.get("proto") or "").startswith("CUSTOM:"):
        cp = cp_by_name(c["proto"][7:])
        if cp:
            st = cp["streams"][1 if n % 100 == 2 else 0]
            if n % 100 == 2 and st["enable"] != "true":
                st = cp["streams"][0]          # podstrumien wylaczony -> glowny
            path = st["path"]
            if path.lower().startswith("rtsp://"):
                return path if "@" in path.split("/", 3)[2] else "rtsp://" + cred + path[7:]
            return f"rtsp://{cred}{c['ip']}:{c['port']}/{path.lstrip('/')}"
    if p.lower().startswith("rtsp://"):
        return p if "@" in p.split("/", 3)[2] else "rtsp://" + cred + p[7:]
    if p:
        return f"rtsp://{cred}{c['ip']}:{c['port']}/{p.lstrip('/')}"
    # kamera IP ma jeden kanal wideo: 101 glowny / 102 pod (numer kanalu PoC = id kamery nie jest numerem kanalu kamery)
    return f"rtsp://{cred}{c['ip']}:{c['port']}/Streaming/Channels/{100 + n % 100}"


def add_cam(name, ip="", port=554, user="", password="", rtsp_main="", rtsp_sub="", cid=None, proto=""):
    with db() as c:
        en = 1
        if cid is not None:
            r0 = c.execute("SELECT enabled FROM cameras WHERE id=?", (cid,)).fetchone()
            if r0 and r0[0] is not None:
                en = r0[0]   # edycja kamery nie moze jej ponownie aktywowac
        if cid is not None and not password:  # panel nie zna hasla -> nie kasuj zapisanego
            r = c.execute("SELECT password, user FROM cameras WHERE id=?", (cid,)).fetchone()
            if r:
                password = r["password"] or ""
                user = user or r["user"] or ""
        if cid is None:
            used = {r[0] for r in c.execute("SELECT id FROM cameras")}
            cid = next(i for i in range(1, MAX_CH + 1) if i not in used)
        if not name:
            name = f"Camera {cid}"
        old = c.execute("SELECT user,password FROM cameras WHERE id=?", (cid,)).fetchone()
        c.execute("INSERT OR REPLACE INTO cameras(id,name,ip,port,user,password,rtsp_main,rtsp_sub,proto,enabled) VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (cid, name, ip, port, user, password, rtsp_main, rtsp_sub, proto, en))
    if old is None or (old[0], old[1]) != (user, password):
        auth_ok(cid)   # zmiana danych logowania -> zdejmij blokade
    if old is None and ip:
        try:
            import ntpd; ntpd.on_new_cam(cid)   # nowa kamera: serwer NTP = NVR (gdy wlaczone w ustawieniach)
        except Exception as e:
            print("ntp hook", e, flush=True)
    return cid


def set_enabled(cid, on):
    with db() as c:
        return c.execute("UPDATE cameras SET enabled=? WHERE id=?", (1 if on else 0, cid)).rowcount


def set_name(cid, name):
    with db() as c:
        return c.execute("UPDATE cameras SET name=? WHERE id=?", (name, cid)).rowcount


def del_cam(cid):
    intercom_mark(cid, False)
    with db() as c:
        return c.execute("DELETE FROM cameras WHERE id=?", (cid,)).rowcount


def _strip_ns(x):
    return re.sub(r'\sxmlns(:\w+)?="[^"]*"', "", x)


def parse_channel(xml):
    """InputProxyChannel (POST/PUT) -> dict pol kamery."""
    r = ET.fromstring(_strip_ns(xml))
    if r.tag != "InputProxyChannel":
        r = r.find(".//InputProxyChannel")
    t = lambda p, d="": (r.findtext(p) or d)
    d = {"name": t("name"), "ip": t(".//ipAddress"), "user": t(".//userName"), "password": t(".//password")}
    pn = t(".//proxyProtocol").strip()
    d["proto"] = "ONVIF" if pn.upper() == "ONVIF" else ("CUSTOM:" + pn if pn and pn.upper() not in ("HIKVISION", "ISAPI") and cp_by_name(pn) else "")
    d["rtsp_main"] = t(".//rtspPath").strip() if d["proto"] == "ONVIF" else ""
    d["rtsp_sub"] = t(".//rtspPathSub").strip() if d["proto"] == "ONVIF" else ""
    mp = t(".//managePortNo").strip()
    d["port"] = int(mp) if d["proto"].startswith("CUSTOM:") and mp.isdigit() else 554  # ISAPI: managePortNo to port SDK, nie RTSP; custom: port RTSP
    cid = t("id")
    d["cid"] = int(cid) if cid.isdigit() and int(cid) > 0 else None
    return d


def _desc(c):
    onvif = c.get("proto") == "ONVIF"
    cust = (c.get("proto") or "")[7:] if (c.get("proto") or "").startswith("CUSTOM:") else ""
    extra = (f"<rtspPath>{escape(c.get('rtsp_main') or '')}</rtspPath><rtspPathSub>{escape(c.get('rtsp_sub') or '')}</rtspPathSub>"
             if onvif else "")
    return (f"<sourceInputPortDescriptor><proxyProtocol>{escape(cust) if cust else ('ONVIF' if onvif else 'HIKVISION')}</proxyProtocol>"
            "<addressingFormatType>ipaddress</addressingFormatType>"
            f"<ipAddress>{escape(c['ip'])}</ipAddress><managePortNo>{c['port']}</managePortNo>"
            f"<srcInputPort>1</srcInputPort><userName>{escape(c['user'])}</userName>"
            f"<streamType>auto</streamType>{extra}</sourceInputPortDescriptor>")


def xml_input_proxy_list():
    body = "".join(f"<InputProxyChannel><id>{chan_of(c['id'])}</id><name>{escape(c['name'])}</name>{_desc(c)}"
                   "<enableAnr>false</enableAnr></InputProxyChannel>" for c in list_cams() if c["enabled"])
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<InputProxyChannelList {NS} size="{MAX_CH}">{body}</InputProxyChannelList>'


def xml_video_input_list():
    active = [c for c in list_cams() if c["enabled"]]
    body = "".join(f"<VideoInputChannel><id>{chan_of(c['id'])}</id><name>{escape(c['name'])}</name>"
                   "<enabled>true</enabled></VideoInputChannel>" for c in active)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<VideoInputChannelList {NS} size="{len(active)}">{body}</VideoInputChannelList>'


def xml_input_proxy_one(cid):
    c = get_cam(cid)
    if not c:
        return None
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<InputProxyChannel {NS}><id>{c["id"]}</id>'
            f'<name>{escape(c["name"])}</name>{_desc(c)}<enableAnr>false</enableAnr></InputProxyChannel>').replace(f"<id>{c['id']}</id>", f"<id>{chan_of(c['id']) or c['id']}</id>", 1)


def xml_status_list():
    body = "".join(f"<InputProxyChannelStatus><id>{chan_of(c['id'])}</id>{_desc(c)}"
                   f"<online>{'true' if c['enabled'] else 'false'}</online></InputProxyChannelStatus>"
                   for c in list_cams() if c["enabled"])
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<InputProxyChannelStatusList {NS}>{body}</InputProxyChannelStatusList>'


def xml_status_one(c):
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<InputProxyChannelStatus {NS}><id>{chan_of(c["id"]) or c["id"]}</id>{_desc(c)}'
            f"<online>{'true' if c['enabled'] else 'false'}</online></InputProxyChannelStatus>")


def _active_ids():
    return [c["id"] for c in list_cams() if c["enabled"]]


# --- stale miejsce domofonu: domofon (z zalozenia 1 szt.) ma ZAWSZE ten sam kanal, niezaleznie od id kamery w bazie.
# Wymiana domofonu (nowe id) nie zmienia kanalu => encje HA (camera.*_701), kanal SDK/RTSP zostaja. Reszta kamer: 1..N z pominieciem tego numeru.
INTERCOM_CH = int(os.environ.get("INTERCOM_CHAN", "7"))   # 0 = wylaczone (stare, czysto pozycyjne numerowanie)


def _ic_file():
    return os.path.join(os.path.dirname(os.path.abspath(DB)), "intercom_ids.json")


def intercom_ids():
    """Id kamer rozpoznanych kiedys jako domofon (zapamietane na dysku, zeby kanal nie skakal gdy domofon chwilowo nie odpowiada)."""
    try:
        return set(json.load(open(_ic_file())))
    except (OSError, ValueError):
        return set()


def intercom_mark(cid, on=True):
    ids = intercom_ids()
    if (cid in ids) == on:
        return
    ids.add(cid) if on else ids.discard(cid)
    try:
        json.dump(sorted(ids), open(_ic_file(), "w"))
    except OSError:
        pass


def _chan_map():
    """cid -> kanal: pierwszy aktywny domofon = INTERCOM_CH, pozostale po kolei 1.. z pominieciem INTERCOM_CH."""
    a = _active_ids()
    m = {}
    ic = None
    if INTERCOM_CH:
        known = intercom_ids()
        ic = next((i for i in a if i in known), None)
        if ic is not None:
            m[ic] = INTERCOM_CH
    n = 0
    for i in a:
        if i == ic:
            continue
        n += 1
        if ic is not None and n == INTERCOM_CH:
            n += 1
        m[i] = n
    return m


def chan_of(cid):
    """Numer kanalu ISAPI: domofon = INTERCOM_CH, reszta 1..N bez dziur (pomijajac INTERCOM_CH); nieaktywna -> None."""
    return _chan_map().get(cid)


def cid_of(chan):
    m = _chan_map()
    for k, v in m.items():
        if v == chan:
            return k
    a = _active_ids()
    return chan if chan in a else None    # alias wsteczny: stare numery = id kamery (poza zakresem), np. 9 dla starego domofonu


_RE_CH = re.compile(r"^(/ISAPI/(?:ContentMgmt/(?:InputProxy|StreamingProxy)|Streaming|System/Video/inputs)/channels/)(\d+)(.*)$")


def isapi_path_in(path):
    """Numer kanalu z sciezki ISAPI (1..N po kolei) -> id kamery. Streaming: <kanal>0<strumien>."""
    m = _RE_CH.match(path)
    if not m:
        return path
    n = int(m.group(2))
    if "Streaming" in m.group(1):
        ch, sub = divmod(n, 100)
        cid = cid_of(ch)
        return f"{m.group(1)}{cid * 100 + sub if cid else 0}{m.group(3)}"
    cid = cid_of(n)
    return f"{m.group(1)}{cid if cid else 0}{m.group(3)}"


def _stream(cid, sub, name):
    ch = chan_of(cid) or cid
    n = ch * 100 + sub
    w, h, br = ((1920, 1080, 4096) if sub == 1 else (640, 360, 512))
    return (f"<StreamingChannel><id>{n}</id><channelName>{escape(name)}</channelName><enabled>true</enabled>"
            "<Transport><maxPacketSize>1000</maxPacketSize><ControlProtocolList>"
            "<ControlProtocol><streamingTransport>RTSP</streamingTransport></ControlProtocol>"
            "</ControlProtocolList></Transport>"
            "<Video><enabled>true</enabled>"
            f"<videoInputChannelID>{ch}</videoInputChannelID><videoCodecType>H.264</videoCodecType>"
            f"<videoScanType>progressive</videoScanType><videoResolutionWidth>{w}</videoResolutionWidth>"
            f"<videoResolutionHeight>{h}</videoResolutionHeight><videoQualityControlType>VBR</videoQualityControlType>"
            f"<maxFrameRate>2500</maxFrameRate><vbrUpperCap>{br}</vbrUpperCap></Video></StreamingChannel>")


def xml_streaming_list():
    body = "".join(_stream(c["id"], s, c["name"]) for c in list_cams() if c["enabled"] for s in (1, 2))
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<StreamingChannelList {NS}>{body}</StreamingChannelList>'


def xml_streaming_one(sid):
    cid, sub = divmod(int(sid), 100)
    c = get_cam(cid)
    if not c or sub not in (1, 2):
        return None
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n'
            + _stream(cid, sub, c["name"]).replace("<StreamingChannel>", f"<StreamingChannel {NS}>", 1))


def empty_list(tag):
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<{tag} {NS}></{tag}>'
