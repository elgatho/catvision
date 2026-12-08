"""Serwer czasu SNTP (UDP 123) w NVR + automatyczne ustawianie go jako serwera NTP w kamerach.
Konfiguracja /data/ntp.json: enabled (serwer), auto_cams (nowa kamera dostaje serwer NTP = NVR), address (adres NVR dla kamer; puste = wykryty
po trasie do kamery). Kamera: PUT System/time/ntpServers/1 + System/time timeMode=NTP; najpierw GET, bez zapisu gdy juz ustawione."""
import os, re, time, socket, struct, threading
import conf

PORT = int(os.environ.get("NTP_PORT", "123"))
DEF = {"enabled": True, "auto_cams": True, "address": "", "tz": "Europe/Warsaw", "tz_cams": True}
# strefy: IANA -> (offset standardowy [h, ze znakiem UTC+], regula DST: "eu" | "us" | "")
ZONES = {"UTC": (0, ""), "Europe/London": (0, "eu"), "Europe/Lisbon": (0, "eu"), "Atlantic/Reykjavik": (0, ""),
         "Europe/Warsaw": (1, "eu"), "Europe/Berlin": (1, "eu"), "Europe/Paris": (1, "eu"), "Europe/Prague": (1, "eu"),
         "Europe/Rome": (1, "eu"), "Europe/Madrid": (1, "eu"), "Europe/Amsterdam": (1, "eu"), "Europe/Vienna": (1, "eu"),
         "Europe/Athens": (2, "eu"), "Europe/Kyiv": (2, "eu"), "Europe/Helsinki": (2, "eu"), "Europe/Bucharest": (2, "eu"),
         "Europe/Istanbul": (3, ""), "Europe/Moscow": (3, ""), "Asia/Dubai": (4, ""), "Asia/Kolkata": (5.5, ""),
         "Asia/Shanghai": (8, ""), "Asia/Tokyo": (9, ""), "Australia/Sydney": (10, ""),
         "America/New_York": (-5, "us"), "America/Chicago": (-6, "us"), "America/Denver": (-7, "us"),
         "America/Los_Angeles": (-8, "us"), "America/Sao_Paulo": (-3, "")}


def _hms(h):
    s = int(round(abs(h) * 3600)); return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60)


def hik_tz(name):
    """IANA -> zapis Hikvision (POSIX z odwroconym znakiem), np. CST-1:00:00DST01:00:00,M3.5.0/02:00:00,M10.5.0/03:00:00."""
    off, rule = ZONES[name]
    out = "CST%s%s" % ("-" if off >= 0 else "+", _hms(off))
    if rule == "eu":   # zmiana o 01:00 UTC
        out += "DST%s,M3.5.0/%s,M10.5.0/%s" % ("01:00:00", _hms(1 + off).rjust(8, "0"), _hms(2 + off).rjust(8, "0"))
    elif rule == "us":   # zmiana o 02:00 czasu lokalnego
        out += "DST01:00:00,M3.2.0/02:00:00,M11.1.0/02:00:00"
    return out

_E = 2208988800   # sekundy 1900 -> 1970
STATE = {"running": False, "error": "", "served": 0, "last": 0}
RESULT = {}       # cid -> {"ts", "ok", "msg"}
_NS = 'xmlns="http://www.isapi.org/ver20/XMLSchema" version="2.0"'


def get_config():
    return {**DEF, **conf.load("ntp.json")}


def set_config(j):
    d = get_config()
    if "enabled" in j: d["enabled"] = bool(j["enabled"])
    if "auto_cams" in j: d["auto_cams"] = bool(j["auto_cams"])
    if "address" in j:
        a = str(j["address"]).strip()
        if a and not re.fullmatch(r"[A-Za-z0-9.\-]{1,100}", a): raise ValueError("bad address")
        d["address"] = a
    if "tz" in j:
        if j["tz"] not in ZONES: raise ValueError("bad timezone")
        d["tz"] = j["tz"]
    if "tz_cams" in j: d["tz_cams"] = bool(j["tz_cams"])
    conf.save("ntp.json", d)
    return d


def status():
    import cams
    names = {c["id"]: c.get("name") or "" for c in cams.list_cams()}
    return dict(get_config(), **STATE, port=PORT, zones=sorted(ZONES, key=lambda z: (ZONES[z][0], z)),
                cams=[dict(id=i, name=names.get(i, ""), **r) for i, r in sorted(RESULT.items()) if i in names])


# ---------- serwer ----------
def _ts(t):
    return struct.pack("!II", int(t) + _E, int((t % 1) * 2**32) & 0xFFFFFFFF)


def reply(req, rx):
    """48-bajtowa odpowiedz SNTP (tryb 4, stratum 3) na zapytanie klienta; None gdy to nie zapytanie klienta."""
    if len(req) < 48: return None
    mode, vn = req[0] & 7, (req[0] >> 3) & 7
    if mode not in (3, 1) or vn < 1: return None
    return (bytes([(vn << 3) | 4, 3, req[2], 0xEC]) + b"\0\0\0\0" + b"\0\0\x01\0" + b"LOCL" +
            _ts(rx - 1) + req[40:48] + _ts(rx) + _ts(time.time()))


def _serve(sock):
    while True:
        cfg_ok = get_config()["enabled"]
        try:
            data, ad = sock.recvfrom(512)
        except socket.timeout:
            if not cfg_ok: return
            continue
        rx = time.time()
        if not cfg_ok: return
        r = reply(data, rx)
        if r:
            try:
                sock.sendto(r, ad); STATE["served"] += 1; STATE["last"] = rx
            except OSError:
                pass


def _loop():
    sock = None
    while True:
        en = get_config()["enabled"]
        if en and sock is None:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.bind(("0.0.0.0", PORT)); s.settimeout(2)
                sock = s; STATE.update(running=True, error="")
                threading.Thread(target=_serve, args=(s,), daemon=True).start()
                print("ntp: serwer na UDP", PORT, flush=True)
            except OSError as e:
                STATE.update(running=False, error=str(e))
        elif not en and sock is not None:
            sock.close(); sock = None; STATE["running"] = False   # watek _serve konczy sie na bledzie/timeoucie
            print("ntp: serwer wylaczony", flush=True)
        time.sleep(2 if sock or not en else 30)


def start():
    threading.Thread(target=_loop, daemon=True).start()


# ---------- kamery ----------
def _my_addr(cam_ip):
    a = get_config()["address"]
    if a: return a
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((cam_ip, 9)); return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


def _tag(x, t):
    m = re.search(r"<%s>([^<]*)</%s>" % (t, t), x or "")
    return m.group(1).strip() if m else None


def apply_cam(cid):
    """Ustawia w kamerze serwer NTP = NVR, timeMode NTP i strefe czasowa. Zwraca (ok, komunikat); None gdy kamera nieosiagalna (do ponowienia)."""
    import camproxy, cams
    c = cams.get_cam(int(cid))
    if not c or not c.get("ip"): return (False, "no camera address")
    cfg = get_config(); base = "/ISAPI/System/time"; msg = []
    want_ntp = cfg["enabled"]; want_tz = cfg["tz_cams"] and cfg["tz"] in ZONES
    if want_ntp:
        addr = _my_addr(c["ip"])
        if not addr or addr.startswith("127."): return (False, "cannot determine NVR address (set it in NTP settings)")
        cur = camproxy.cam_isapi(cid, "GET", base + "/ntpServers/1")
        if cur is None: return None
        if cur[0] == 200 and _tag(cur[1], "ipAddress") == addr and (_tag(cur[1], "portNo") or "123") == "123":
            pass
        else:
            body = (f'<?xml version="1.0" encoding="UTF-8"?><NTPServer {_NS}><id>1</id><addressingFormatType>ipaddress</addressingFormatType>'
                    f'<ipAddress>{addr}</ipAddress><portNo>123</portNo><synchronizeInterval>60</synchronizeInterval></NTPServer>')
            r = camproxy.cam_isapi(cid, "PUT", base + "/ntpServers/1", body)
            if r is None: return None
            if r[0] not in (200, 201):   # starsze firmware: cala lista
                r = camproxy.cam_isapi(cid, "PUT", base + "/ntpServers", f'<?xml version="1.0" encoding="UTF-8"?><NTPServerList {_NS}>' + body.split("?>", 1)[1] + "</NTPServerList>")
                if r is None or r[0] not in (200, 201): return (False, "camera rejected NTP server (HTTP %s)" % (r[0] if r else "?"))
        msg.append("NTP server %s" % addr)
    if want_ntp or want_tz:
        t = camproxy.cam_isapi(cid, "GET", base)
        if t is None: return None
        if t[0] == 200:
            x = t[1]; ch = False
            if want_ntp and _tag(x, "timeMode") != "NTP":
                x = re.sub(r"<timeMode>[^<]*</timeMode>", "<timeMode>NTP</timeMode>", x); ch = True
            if want_ntp and "<localTime>" in x:
                x = re.sub(r"<localTime>[^<]*</localTime>", "", x)   # w trybie NTP czas lokalny pochodzi z serwera
            if want_tz:
                tz = hik_tz(cfg["tz"])
                if _tag(x, "timeZone") != tz:
                    x = re.sub(r"<timeZone>[^<]*</timeZone>", "<timeZone>%s</timeZone>" % tz, x) if "<timeZone>" in x else x.replace("</Time>", "<timeZone>%s</timeZone></Time>" % tz); ch = True
                msg.append("timezone %s" % cfg["tz"])
            if ch:
                r = camproxy.cam_isapi(cid, "PUT", base, x)
                if r is None: return None
                if r[0] not in (200, 201): return (False, "camera rejected time settings (HTTP %s)" % r[0])
    return (True, ", ".join(msg) or "nothing to do")


def _locked(cid):
    import cams
    if int(cid) in cams.intercom_ids():
        import intercom
        with intercom._LK: return apply_cam(cid)
    return apply_cam(cid)


def _apply_logged(cid, tries=1, wait=30):
    for i in range(tries):
        r = _locked(cid)
        if r is not None: break
        if i + 1 < tries: time.sleep(wait)
    if r is None: r = (False, "camera unreachable")
    RESULT[int(cid)] = {"ts": time.time(), "ok": r[0], "msg": r[1]}
    print("ntp: cam", cid, "->", r[1], flush=True)
    return r


def on_new_cam(cid):
    """Po dodaniu kamery: ustaw NTP (kamera moze jeszcze startowac - kilka prob)."""
    cfg = get_config()
    if cfg["auto_cams"] and (cfg["enabled"] or cfg["tz_cams"]):
        threading.Thread(target=_apply_logged, args=(cid, 6, 30), daemon=True).start()


def apply_all():
    import cams
    ids = [c["id"] for c in cams.list_cams() if c.get("enabled", 1) and c.get("ip")]
    threading.Thread(target=lambda: [_apply_logged(i) for i in ids], daemon=True).start()   # po kolei: domofon nie lubi rownoleglych zapytan
    return ids
