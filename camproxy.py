"""Proxy ISAPI do kamer: cam_isapi, obraz/overlay, stream_pass, smart_*, tmp_*, caps_merged, cap_probe."""
import subprocess, json, threading, time, sys, argparse, hashlib, os, secrets, re, mimetypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from xml.sax.saxutils import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db as _dbm
import conf
import mailer, mqttha
import cams, playback, storage
import isapi_common

RE_IMG = re.compile(r"^/ISAPI/(?:Image|ContentMgmt/ImageProxy)/channels/(\d+)(/capabilities)?$")
IMG_DEF = {"brightnessLevel": 50, "contrastLevel": 50, "saturationLevel": 50, "hueLevel": 50}


def img_load(ch):
    d = conf.load("image_settings.json").get(str(ch), {})
    return {k: int(d.get(k, v)) for k, v in IMG_DEF.items()}


def img_save(ch, body):
    cur = img_load(ch)
    for k in IMG_DEF:
        m = re.search(rf"<{k}>\s*(\d+)\s*</{k}>", body)
        if m:
            cur[k] = max(0, min(100, int(m.group(1))))
    conf.put("image_settings.json", str(ch), cur)


def img_xml(ch, cap):
    if cap:
        return isapi_common._x("ImageCap", "".join(f'<{k} min="0" max="100" def="50"/>' for k in IMG_DEF))
    return isapi_common._x("ImageChannel", f"<id>{ch}</id><Color>" + "".join(f"<{k}>{v}</{k}>" for k, v in img_load(ch).items()) + "</Color>")


RE_CHX = re.compile(r"^/ISAPI/(?:System/Video/inputs|ContentMgmt/InputProxy)/channels/(\d+)(?:/video)?/(overlays/capabilities|overlays|privacyMask/regions|privacyMask)$")
CHX_DEF = {
    "overlays/capabilities": ('VideoOverlayCap', '<transparent opt="true,false">false</transparent><flashing opt="true,false">false</flashing>'
        '<channelNameOverlay><enabled opt="true,false">true</enabled></channelNameOverlay>'
        '<DateTimeOverlay><enabled opt="true,false">true</enabled><dateStyle opt="YYYY-MM-DD,MM-DD-YYYY,DD-MM-YYYY">YYYY-MM-DD</dateStyle>'
        '<timeStyle opt="24hour,12hour">24hour</timeStyle><displayWeek opt="true,false">true</displayWeek></DateTimeOverlay>'
        '<fontSize opt="16*16,24*24,32*32,48*48,64*64">24*24</fontSize><TextOverlayList size="4"><TextOverlay><displayText min="0" max="44"/></TextOverlay></TextOverlayList>'),
    "overlays": ('VideoOverlay', '<normalizedScreenSize><normalizedScreenWidth>704</normalizedScreenWidth><normalizedScreenHeight>576</normalizedScreenHeight></normalizedScreenSize>'
        '<channelNameOverlay><enabled>true</enabled><positionX>0</positionX><positionY>544</positionY></channelNameOverlay>'
        '<DateTimeOverlay><enabled>true</enabled><positionX>0</positionX><positionY>0</positionY><dateStyle>YYYY-MM-DD</dateStyle><timeStyle>24hour</timeStyle><displayWeek>true</displayWeek></DateTimeOverlay>'
        '<fontSize>24*24</fontSize><transparent>false</transparent><flashing>false</flashing>'),
    "privacyMask": ('PrivacyMask', '<enabled>false</enabled><normalizedScreenSize><normalizedScreenWidth>704</normalizedScreenWidth><normalizedScreenHeight>576</normalizedScreenHeight></normalizedScreenSize><PrivacyMaskRegionList/>'),
    "privacyMask/regions": ('PrivacyMaskRegionList', ''),
}


def chx_get(ch, kind):
    root, inner = CHX_DEF[kind]
    v = conf.load("channel_xml.json").get(f"{ch}/{kind}")
    return v or isapi_common._x(root, f"<id>{ch}</id>{inner}" if kind == "overlays" else inner)


def chx_put(ch, kind, body):
    conf.put("channel_xml.json", f"{ch}/{kind}", body)


_NOSUP = set()


def cam_isapi(cid, method, path, body=None, quiet=False):
    """Przekazuje zadanie do ISAPI kamery (digest/basic). Zwraca (kod, tekst); None gdy kamera nieosiagalna/nieskonfigurowana."""
    import urllib.request, urllib.error
    c = cams.get_cam(int(cid))
    if not c or not c.get("ip"):
        return None
    if not c.get("password"):
        return None
    if cams.auth_blocked(cid):
        return None
    base = f"http://{c['ip']}"
    pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    pm.add_password(None, base, c.get("user") or "", c.get("password") or "")
    op = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(pm), urllib.request.HTTPBasicAuthHandler(pm))
    rq = urllib.request.Request(base + path, data=body.encode() if body is not None else None, method=method,
                                headers={"Content-Type": "application/xml"})
    try:
        with op.open(rq, timeout=8) as r:
            cams.auth_ok(cid)
            return r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        if e.code == 401:
            print("cam_isapi auth failed", cid, e.code, "- pauza 10 min (ochrona przed blokada IP)")
            cams.auth_fail(cid, "ISAPI 401")
            return None
        t = e.read().decode(errors="replace")
        if quiet:
            return e.code, t
        if method == "GET" and e.code in (403, 404) and "notSupport" in t:
            k = (int(cid), path.lower())
            if k not in _NOSUP:  # funkcja nieobslugiwana przez kamere - logujemy raz, bez tresci odpowiedzi
                _NOSUP.add(k)
                print("cam_isapi notSupport", cid, path, flush=True)
            return e.code, t
        if method == "GET" and e.code in (403, 404) and "callstatus" in path.lower():   # sondowanie czy kamera to domofon: logujemy raz na (kamera, kod)
            k = (int(cid), path.lower(), e.code)
            if k in _NOSUP: return e.code, t
            _NOSUP.add(k)
        if method == "GET" and e.code == 500 and "diskfull" in t.lower():   # kamera bez/z pelna karta SD: firmware zwraca 500 na czesc zapytan; logujemy raz na (kamera, sciezka)
            k = (int(cid), path.lower(), "diskfull")
            if k not in _NOSUP:
                _NOSUP.add(k)
                print("cam_isapi diskfull", cid, path, "- kamera zglasza brak miejsca/karty SD (blad firmware, nie NVR); kolejne takie bledy nie beda logowane", flush=True)
            return e.code, t
        print("cam_isapi ERR", cid, method, path, e.code, "REQ:", (body or "")[:3000].replace("\n", " "), "RESP:", t[:600].replace("\n", " "), flush=True)
        return e.code, t
    except Exception as e:
        if not quiet:
            print("cam_isapi", cid, method, path, e)
        return None


_COLOR_RE = re.compile(r"<Color\b[^>]*>.*?</Color>", re.S)


def img_color_first(code, xml):
    """Panel czyta brightnessLevel przez find().eq(0); w XML kamery pierwszy jest LaserLight -> przenosimy <Color> na poczatek."""
    m = _COLOR_RE.search(xml)
    if code != 200 or not m:
        return code, xml
    rest = xml[:m.start()] + xml[m.end():]
    r = re.search(r"<ImageChannel\b[^>]*>", rest)
    if not r:
        return code, xml
    return code, rest[:r.end()] + "\n" + m.group(0) + rest[r.end():]


def img_put_cam(cid, body):
    """Podmienia tylko <Color> w aktualnym XML kamery (panel edytuje wylacznie Color), reszta bez zmian."""
    mb = _COLOR_RE.search(body)
    cur = cam_isapi(cid, "GET", "/ISAPI/Image/channels/1")
    if not mb or not cur or cur[0] != 200 or not _COLOR_RE.search(cur[1]):
        return cam_isapi(cid, "PUT", "/ISAPI/Image/channels/1", body)
    new = _COLOR_RE.sub(lambda _m: mb.group(0), cur[1], count=1)
    return cam_isapi(cid, "PUT", "/ISAPI/Image/channels/1", new)


def overlays_norm(cid, body):
    """Panel wysyla XML bez xmlns, z ulamkowymi pozycjami i 8 polami TextOverlay; kamera odrzuca (badXmlContent). Normalizujemy."""
    NSU = "http://www.std-cgi.com/ver20/XMLSchema"
    if "<VideoOverlay" in body and "xmlns=" not in body.split("<VideoOverlay", 1)[1].split(">", 1)[0]:
        body = body.replace("<VideoOverlay", f'<VideoOverlay version="2.0" xmlns="{NSU}"', 1)
    body = re.sub(r"<(position[XY])>\s*([0-9.]+)\s*</\1>", lambda m_: f"<{m_.group(1)}>{int(round(float(m_.group(2))))}</{m_.group(1)}>", body)
    cur = cam_isapi(cid, "GET", "/ISAPI/System/Video/inputs/channels/1/overlays")
    if cur and cur[0] == 200:
        ids = set(re.findall(r"<TextOverlay>\s*<id>(\d+)</id>", cur[1]))
        def keep(m_):
            i = re.search(r"<id>(\d+)</id>", m_.group(0)).group(1)
            return m_.group(0) if (i in ids or "<enabled>true</enabled>" in m_.group(0)) else ""
        body = re.sub(r"<TextOverlay>.*?</TextOverlay>", keep, body, flags=re.S)
    return body


def cam_path(m_img, m_chx):
    if m_img:
        return "/ISAPI/Image/channels/1" + ("/capabilities" if m_img.group(2) else "")
    return f"/ISAPI/System/Video/inputs/channels/1/{m_chx.group(2)}"


RE_MODE = re.compile(r"^/ISAPI/(?:Image|ContentMgmt/ImageProxy)/channels/(\d+)/(BLC|HLC|WDR)(?:/[^/]*)?$")


RE_TWA = re.compile(r"^/ISAPI/System/TwoWayAudio/channels/(\d+)(/capabilities)?$")
RE_STREAM = re.compile(r"^/ISAPI/(?:Streaming|ContentMgmt/StreamingProxy)/channels/(\d+)$")
RE_STREAMX = re.compile(r"^/ISAPI/(?:Streaming|ContentMgmt/StreamingProxy)/channels/(\d+)(/capabilities)?$")


def stream_pass(method, m, body=None):
    """Ustawienia strumienia (Video/Audio): zadanie idzie do kamery jako kanal 1 (101/102); id w odpowiedzi/zadaniu mapowane na numer kanalu PoC."""
    n = int(m.group(1)); cid, sub = divmod(n, 100)
    if sub not in (1, 2) or not cams.get_cam(cid):
        return None
    cam_id = 100 + sub
    if body is not None:
        body = re.sub(r"(<id>)\d+(</id>)", rf"\g<1>{cam_id}\2", body, 1)
        body = re.sub(r"(<videoInputChannelID>)\d+(</videoInputChannelID>)", r"\g<1>1\2", body)
    r = cam_isapi(cid, method, f"/ISAPI/Streaming/channels/{cam_id}" + (m.group(2) or ""), body)
    if r and r[0] == 200 and method == "GET" and not m.group(2):
        t = re.sub(r"(<id>)\d+(</id>)", rf"\g<1>{n}\2", r[1], 1)
        r = (r[0], re.sub(r"(<videoInputChannelID>)\d+(</videoInputChannelID>)", rf"\g<1>{cid}\2", t))
    return r


RE_TMP = re.compile(r"^/ISAPI/(?:(?:System/Video/inputs|ContentMgmt/InputProxy)/channels/(\d+)(?:/video)?/tamperDetection(/regions)?|Event/triggers/tamper-(\d+)|Event/schedules/tamperDetections/Tamperdetection_video(\d+))$")


def tmp_key(m):
    if m.group(1):
        return m.group(1), "tamper" + ("/regions" if m.group(2) else "")
    if m.group(3):
        return m.group(3), "tamperLink"
    return m.group(4), "tamperSched"


def tmp_default(ch, kind):
    if kind == "tamperLink":
        return isapi_common._x("EventTrigger", f"<id>tamper-{ch}</id><eventType>tamperdetection</eventType><videoInputChannelID>{ch}</videoInputChannelID><EventTriggerNotificationList/>")
    if kind == "tamperSched":
        blocks = "".join(f"<TimeBlock><dayOfWeek>{d}</dayOfWeek><TimeRange><beginTime>00:00</beginTime><endTime>24:00</endTime></TimeRange></TimeBlock>" for d in range(1, 8))
        return isapi_common._x("Schedule", f"<id>Tamperdetection_video{ch}</id><eventType>tamperdetection</eventType><videoInputChannelID>{ch}</videoInputChannelID><TimeBlockList>{blocks}</TimeBlockList><HolidayBlockList/>")
    if kind == "tamper/regions":
        return isapi_common._x("TamperDetectionRegionList", "")
    return isapi_common._x("TamperDetection", "<enabled>false</enabled><tampersensitivityLevel>50</tampersensitivityLevel><normalizedScreenSize><normalizedScreenWidth>704</normalizedScreenWidth><normalizedScreenHeight>576</normalizedScreenHeight></normalizedScreenSize><TamperDetectionRegionList><TamperDetectionRegion><id>1</id><enabled>true</enabled><RegionCoordinatesList><RegionCoordinates><positionX>0</positionX><positionY>0</positionY></RegionCoordinates><RegionCoordinates><positionX>704</positionX><positionY>0</positionY></RegionCoordinates><RegionCoordinates><positionX>704</positionX><positionY>576</positionY></RegionCoordinates><RegionCoordinates><positionX>0</positionX><positionY>576</positionY></RegionCoordinates></RegionCoordinatesList></TamperDetectionRegion></TamperDetectionRegionList>")


RE_SMART = re.compile(r"^/ISAPI/(?:(Smart/(?i:LineDetection|FieldDetection|RegionEntrance|RegionExiting|SceneChangeDetection|FaceDetect|DefocusDetection|Loitering|Parking|Group|RapidMove|UnattendedBaggage|AttendedBaggage)/)(\d+)(/.*)?|(Smart/AudioDetection/channels/)(\d+)(/.*)?|(Smart/channels/)(\d+)(/.*)?|(Event/triggers/[A-Za-z]+-)(\d+)(/.*)?|(Event/schedules/[A-Za-z]+/[A-Za-z]+(?:_video|-))(\d+))$")


_SMART_NAMES = ("LineDetection", "FieldDetection", "RegionEntrance", "RegionExiting", "SceneChangeDetection", "FaceDetect", "DefocusDetection", "Loitering", "Parking", "Group", "RapidMove", "UnattendedBaggage", "AttendedBaggage")


def smart_map(path):
    """Sciezka panelu (kanal N) -> (N, sciezka kamery z kanalem 1)."""
    m = RE_SMART.match(path)
    if not m:
        return None
    g = m.groups()
    for i in range(0, len(g), 3):
        if g[i]:
            seg = g[i]
            low = seg.lower()
            for nm in _SMART_NAMES:
                if low == "smart/" + nm.lower() + "/":
                    seg = "Smart/" + nm + "/"
                    break
            return g[i + 1], "/ISAPI/" + seg + "1" + ((g[i + 2] or "") if i + 2 < len(g) else "")
    return None


def smart_req(ch, body):
    if ch == "1" or not body:
        return body
    body = re.sub(r"(<(?:videoInputChannelID|dynVideoInputChannelID)>)%s(</)" % ch, r"\g<1>1\2", body)
    return re.sub(r"(-|_video)%s(</id>)" % ch, r"\g<1>1\2", body)


def smart_resp(ch, text):
    if ch == "1" or not text:
        return text
    text = re.sub(r"(<(?:videoInputChannelID|dynVideoInputChannelID)>)1(</)", r"\g<1>%s\2" % ch, text)
    return re.sub(r"(-|_video)1(</id>)", r"\g<1>%s\2" % ch, text)


def smart_proxy(method, path, query="", body=None):
    mp = smart_map(path)
    if not mp:
        return None
    ch, cp = mp
    r = cam_isapi(ch, method, cp + ("?" + query if query else ""), smart_req(ch, body))
    if r is None:
        return None
    return r[0], smart_resp(ch, r[1])


def tmp_cam_path(m):
    ch, kind = tmp_key(m)
    if kind.startswith("tamper") and "/" in kind or kind == "tamper":
        return ch, "/ISAPI/System/Video/inputs/channels/1/tamperDetection" + ("/regions" if kind.endswith("regions") else "")
    if kind == "tamperLink":
        return ch, "/ISAPI/Event/triggers/tamper-1"
    return ch, "/ISAPI/Event/schedules/tamperDetections/Tamperdetection_video1"


def tmp_get(m):
    ch, cp = tmp_cam_path(m)
    r = cam_isapi(ch, "GET", cp)
    if r and r[0] == 200:
        return 200, smart_resp(ch, r[1])
    ch, kind = tmp_key(m)
    v = conf.load("channel_xml.json").get(f"{ch}/{kind}")
    return 200, v or tmp_default(ch, kind)


def tmp_put(m, body):
    ch, cp = tmp_cam_path(m)
    r = cam_isapi(ch, "PUT", cp, smart_req(ch, body))
    if r and r[0] == 200:
        return r
    ch, kind = tmp_key(m)
    chx_put(ch, kind, body)
    return None


RE_EVT = re.compile(r"^/ISAPI/(?:(?:System/Video/inputs|ContentMgmt/InputProxy)/channels/(\d+)(?:/video)?/motionDetection(/capabilities|/layout/capabilities)?|Event/triggers/VMD-(\d+)|Event/schedules/motionDetections/VMD_video(\d+)|Event/triggersCap)$")


RE_CAP = re.compile(r"^/ISAPI/(?:Event/capabilities|Smart/capabilities|Event/channels/(\d+)/capabilities)$")


def evt_target(m, path):
    """Mapowanie sciezek panelu (NVR) na sciezki kamery (kanal zawsze 1)."""
    if m.group(1):
        suf = "/capabilities" if m.group(2) else ""
        return m.group(1), "/ISAPI/System/Video/inputs/channels/1/motionDetection" + suf
    if m.group(3):
        return m.group(3), "/ISAPI/Event/triggers/VMD-1"
    if m.group(4):
        return m.group(4), "/ISAPI/Event/schedules/motionDetections/VMD_video1"
    return "1", "/ISAPI/Event/triggersCap"


_CAPS_CACHE = {}


def caps_merged(path):
    """Event/Smart capabilities = suma (OR) flag isSupport* ze wszystkich kamer."""
    c = _CAPS_CACHE.get(path)
    if c and time.time() - c[0] < 60:
        return c[1]
    texts = []
    for cam in cams.list_cams():
        try:
            r = cam_isapi(cam["id"], "GET", path)
        except Exception:
            r = None
        if r and r[0] == 200:
            texts.append(r[1])
    if not texts:
        return None
    out = texts[0]
    for tag in set(re.findall(r"<(isSupport\w+)>", "".join(texts))):
        on = any(("<%s>true</%s>" % (tag, tag)) in t for t in texts)
        if ("<%s>" % tag) in out:
            out = re.sub(r"<%s>\w+</%s>" % (tag, tag), "<%s>%s</%s>" % (tag, "true" if on else "false", tag), out)
        elif on:
            out = re.sub(r"(</\w+>\s*)$", lambda mm: "<%s>true</%s>\n" % (tag, tag) + mm.group(1), out)
    if path.endswith("Event/capabilities"):
        for tag, _t in EXC_CAP:
            if "<%s>" % tag not in out:
                out = re.sub(r"</EventCap>", "<%s>true</%s>\n</EventCap>" % (tag, tag), out)
    if path.endswith("Event/capabilities") and "isSupportChannelEventCap" not in out:
        out = re.sub(r"</EventCap>", "<isSupportChannelEventCap>true</isSupportChannelEventCap>\n</EventCap>", out)
    r = (200, out)
    _CAPS_CACHE[path] = (time.time(), r)
    return r



# --- Event/triggers (hikvision_next tworzy z tego encje binary_sensor/switch per kanal) + push alertow do HA (httpHosts) ---
EVT_TYPES = ("VMD", "tamperdetection", "videoloss", "fielddetection", "linedetection", "regionEntrance", "regionExiting", "PIR", "facedetection", "scenechangedetection", "faceSnap", "storageDetection", "badvideo", "videomismatch")
_TRIG_CACHE = {}
_TRIG_NS = "http://www.std-cgi.com/ver20/XMLSchema"


def _trigger_xml(tid, etype, ch):
    return (f'<EventTrigger version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema"><id>{tid}-{ch}</id><eventType>{etype}</eventType>'
            f'<dynVideoInputChannelID>{ch}</dynVideoInputChannelID><EventTriggerNotificationList>'
            f'<EventTriggerNotification><id>center</id><notificationMethod>center</notificationMethod></EventTriggerNotification>'
            f'</EventTriggerNotificationList></EventTrigger>')


def cam_event_types(cid):
    """Typy zdarzen per kanal obslugiwane przez kamere (z jej Event/triggers); wynik cache 60 s. Brak odpowiedzi -> wszystkie."""
    c = _TRIG_CACHE.get(cid)
    if c and time.time() - c[0] < 60:
        return c[1]
    r = cam_isapi(cid, "GET", "/ISAPI/Event/triggers")
    if r and r[0] == 200:
        have = {t.lower() for t in re.findall(r"<eventType>([^<]+)</eventType>", r[1])}
        types = [t for t in EVT_TYPES if t.lower() in have or t == "videoloss"]
        if not types:
            types = list(EVT_TYPES)
    else:
        types = list(EVT_TYPES)
    _TRIG_CACHE[cid] = (time.time(), types)
    return types


# ---------- Funkcje obslugiwane przez kamere: sprawdzane raz (przy dodaniu/zmianie adresu), wynik w bazie ----------
CAP_PROBES = [("motion", "/ISAPI/System/Video/inputs/channels/1/motionDetection"),
              ("tamper", "/ISAPI/System/Video/inputs/channels/1/tamperDetection"),
              ("line", "/ISAPI/Smart/LineDetection/1"), ("field", "/ISAPI/Smart/FieldDetection/1"),
              ("regionEntrance", "/ISAPI/Smart/regionEntrance/1"), ("regionExiting", "/ISAPI/Smart/regionExiting/1"),
              ("face", "/ISAPI/Smart/FaceDetect/1"), ("pir", "/ISAPI/WLAlarm/PIR"), ("scene", "/ISAPI/Smart/SceneChangeDetection/1"), ("audio", "/ISAPI/System/Audio/channels"),
              ("twoway", "/ISAPI/System/TwoWayAudio/channels"), ("io", "/ISAPI/System/IO/inputs"),
              ("ptz", "/ISAPI/PTZCtrl/channels/1/capabilities")]
_OTHER_TAGS = ("Loitering", "Group", "RapidMove", "Parking", "UnattendedBaggage", "AttendedBaggage", "DefocusDetection", "SceneChangeDetection", "AudioDetection", "FaceDetect")
CAP_PROBES2 = [("vehicle", "/ISAPI/ITC/capability", lambda t: "<isSupportVehicleDetection>true<" in t),
               ("behavior", "/ISAPI/Intelligent/channels/1/capabilities", lambda t: "<isBehaviorSupport>true<" in t),
               ("other", "/ISAPI/Smart/capabilities", lambda t: any("<isSupport%s>true<" % x in t for x in _OTHER_TAGS))]
_CAP_RUN = set()


def _cap_sig(c):
    return f"{c.get('ip')}|{c.get('port')}|{c.get('user')}|v6"


def _cap_load():
    with cams.db() as d:
        d.execute("CREATE TABLE IF NOT EXISTS cam_caps(cam INTEGER PRIMARY KEY, sig TEXT, ts REAL, funcs TEXT)")
        return {r[0]: (r[1], r[2], r[3]) for r in d.execute("SELECT cam,sig,ts,funcs FROM cam_caps")}


def cap_probe(cid):
    """Pyta kamere o funkcje (jednorazowo). Kamera nieosiagalna/bez ISAPI -> nic nie zapisujemy (sprobuje przy nastepnym odczycie)."""
    cid = int(cid)
    if cid in _CAP_RUN:
        return
    _CAP_RUN.add(cid)
    try:
        c = cams.get_cam(cid)
        if not c or not c.get("ip") or not c.get("password"):
            return
        found = []
        for key, path in CAP_PROBES:
            r = cam_isapi(cid, "GET", path)
            if r is None:
                return
            if r[0] == 200 and (key != "io" or "<IOInputPort>" in r[1]):   # pusta lista wejsc = brak wejsc alarmowych
                found.append(key)
        for key, path, test in CAP_PROBES2:
            r = cam_isapi(cid, "GET", path)
            if r is None:
                return
            if r[0] == 200 and test(r[1]):
                found.append(key)
        with cams.db() as d:
            d.execute("CREATE TABLE IF NOT EXISTS cam_caps(cam INTEGER PRIMARY KEY, sig TEXT, ts REAL, funcs TEXT)")
            d.execute("INSERT OR REPLACE INTO cam_caps VALUES(?,?,?,?)", (cid, _cap_sig(c), time.time(), ",".join(found)))
        print("cap_probe cam", cid, "->", ",".join(found) or "-", flush=True)
    except Exception as e:
        print("cap_probe", cid, e, flush=True)
    finally:
        _CAP_RUN.discard(cid)


def event_triggers_xml():
    out = []
    for c in cams.list_cams():
        if not c.get("enabled", True):
            continue
        for t in cam_event_types(c["id"]):
            tid = {"tamperdetection": "tamper"}.get(t, t)
            out.append(_trigger_xml(tid, t, c["id"]))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<EventTriggerList version="1.0" xmlns="%s">' % _TRIG_NS) + "".join(out) + "</EventTriggerList>"


RE_INTL = re.compile(r"^/ISAPI/Intelligent/channels/(\d+)(/.*)?$")
RE_EXC = re.compile(r"^/ISAPI/Event/triggers/(diskfull|diskerror|nicbroken|ipconflict|illaccess)$")
EXC_CAP = (("isSupportHDFull", "diskfull"), ("isSupportHDError", "diskerror"), ("isSupportNicBroken", "nicbroken"),
           ("isSupportIpConflict", "ipconflict"), ("isSupportIllAccess", "illaccess"))


def exc_get(t):
    v = conf.load("exception_triggers.json").get(t)
    return v or ('<?xml version="1.0" encoding="UTF-8"?>\n<EventTrigger version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema"><id>%s</id><eventType>%s</eventType>'
                 '<EventTriggerNotificationList></EventTriggerNotificationList></EventTrigger>' % (t, t))


def exc_put(t, body):
    conf.put("exception_triggers.json", t, body)


RE_VL = re.compile(r"^/ISAPI/(?:ContentMgmt/InputProxy|System/Video/inputs)/channels/(\d+)(?:/video)?/videoLoss$")


def videoloss_get(ch):
    v = conf.load("channel_xml.json").get(f"{ch}/videoLoss")
    return v or ('<?xml version="1.0" encoding="UTF-8" ?>\n<VideoLoss version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema">\n<enabled>false</enabled>\n</VideoLoss>')
