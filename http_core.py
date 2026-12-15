"""Serwer HTTP: dynamic(), routing (klasa H), uwierzytelnianie, statyki panelu."""
import subprocess, json, threading, time, sys, argparse, hashlib, os, secrets, re, mimetypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from xml.sax.saxutils import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db as _dbm
import conf
import mailer, mqttha, auth
import cams, playback, storage
import camproxy
import isapi_common
import uiauth
import poc_api

def dynamic(path, query=""):
    r = storage.handle("GET", path) or storage.tracks_handle("GET", path) or storage.snap_handle("GET", path)
    if r:
        return r
    if isapi_common.RE_UPERM.match(path):
        return isapi_common._x("UserPermission", "<userID>1</userID><userType>Administrator</userType>")
    m = camproxy.RE_VL.match(path)
    if m:
        return 200, camproxy.videoloss_get(m.group(1))
    if path == "/ISAPI/System/Network/mailing":
        return 200, mailer.to_xml()
    if path == "/ISAPI/System/Network/mailing/capabilities":
        return 200, mailer.cap_xml()
    m = isapi_common.RE_CP.match(path)
    if m:
        if not m.group(1):
            return 200, cams.cp_list_xml()
        n = int(m.group(1))
        if not 1 <= n <= cams.CUSTOM_N:
            return 400, status(5, "Invalid custom protocol id", path)
        return 200, (cams.cp_cap_xml(n) if m.group(2) else cams.cp_xml(n))
    m = isapi_common.RE_PROXY.match(path)
    if m:
        return cams.xml_input_proxy_one(int(m.group(1)))
    m = camproxy.RE_INTL.match(path)
    if m:
        r = camproxy.cam_isapi(m.group(1), "GET", "/ISAPI/Intelligent/channels/1" + m.group(2) + (("?" + query) if query else ""))
        if r:
            return r
    m = camproxy.RE_EXC.match(path)
    if m:
        return camproxy.exc_get(m.group(1))
    m = camproxy.RE_TWA.match(path)
    if m:
        r = camproxy.cam_isapi(m.group(1), "GET", f"/ISAPI/System/TwoWayAudio/channels/1{m.group(2) or ''}")
        if r:
            return (r[0], re.sub(r"(<id>)\d+(</id>)", rf"\g<1>{m.group(1)}\2", r[1], 1))
    m = camproxy.RE_STREAMX.match(path)
    if m:
        r = camproxy.stream_pass("GET", m)
        if r:
            return r
        if not m.group(2):
            return cams.xml_streaming_one(m.group(1))
    m = camproxy.RE_CHX.match(path)
    if m:
        r = camproxy.cam_isapi(m.group(1), "GET", camproxy.cam_path(None, m))
        if r:
            return r
        return camproxy.chx_get(m.group(1), m.group(2))
    m = camproxy.RE_TMP.match(path)
    if m:
        return camproxy.tmp_get(m)
    r = camproxy.smart_proxy("GET", path, query)
    if r and re.match(r"^/ISAPI/Smart/|^/ISAPI/Event/(?:triggers|schedules)/", path) and not (camproxy.RE_TMP.match(path) or camproxy.RE_EVT.match(path)):
        return r
    m = camproxy.RE_CAP.match(path)
    if m:
        if not m.group(1):
            r = camproxy.caps_merged(path)
            if r:
                return r
        r = camproxy.cam_isapi(m.group(1) or "1", "GET", "/ISAPI/Event/channels/1/capabilities" if m.group(1) else path)
        if r and r[0] == 200:
            return r
    m = camproxy.RE_EVT.match(path)
    if m:
        cid, cp = camproxy.evt_target(m, path)
        r = camproxy.cam_isapi(cid, "GET", cp)
        return r if r else None
    m = camproxy.RE_MODE.match(path)
    if m:
        r = camproxy.cam_isapi(m.group(1), "GET", "/ISAPI/Image/channels/1/" + m.group(2))
        if r:
            return r
        return 200, isapi_common._x(m.group(2), "<enabled>false</enabled>")
    m = camproxy.RE_IMG.match(path)
    if m:
        r = camproxy.cam_isapi(m.group(1), "GET", camproxy.cam_path(m, None))
        if r:
            return r if m.group(2) else camproxy.img_color_first(*r)
        return camproxy.img_xml(m.group(1), bool(m.group(2)))
    return None
try:   # odpowiedzi statyczne zebrane z prawdziwego urzadzenia (bez danych specyficznych: MAC/IP/serial)
    import json as _json
    REAL = _json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "isapi_real.json"), encoding="utf-8"))
except (OSError, ValueError):
    REAL = {}
REAL404 = ("/ISAPI/Intelligent/AIOpenPlatform/algorithmModel/management", "/ISAPI/Event/PTEventCfg",
           "/ISAPI/ContentMgmt/audioChannel/GetAudioChannelList", "/ISAPI/System/InformedConsentMgr/AuthorizeMicAcquisitionParam",
           "/ISAPI/System/Video/outputs/PreviewSwitch/capabilities", "/ISAPI/System/Network/telnetd",
           "/ISAPI/Intelligent/FDLib/capabilities", "/ISAPI/System/algorithmsVersion",
           "/ISAPI/ContentMgmt/workmode/capabilities", "/ISAPI/System/externalDevice/capabilities")
# funkcje sprzetowe/chmurowe, ktorych PoC nie ma - prawdziwy rejestrator odpowiada 404/notSupport, wiec nie logujemy ich jako braki
UNSUPPORTED = re.compile(r"^/ISAPI/(System/(IO/outputs/capabilities|deviceInfo/capabilities|Hardware|downloadHelp/capabilities|"
    r"Video/inputs/MotionDetectionResolution|Network/(intelligentBoost|EZVIZ|platformAccessFilter/capabilities|interfaces|SIP|Email/OutlookEmailList|Bond))"
    r"|Security/(adminAccesses/capabilities|previewLinkNum/capabilities|extern/capabilities)"
    r"|Event/triggers/notifications/channels/(whiteLightAlarm|AudioAlarm)"
    r"|Event/notification/Streaming/\d+/capabilities|ContentMgmt/IOProxy/outputs)")
MISS_LOG = os.environ.get("MISS_LOG", os.path.join(os.path.dirname(os.path.abspath(__file__)), "misses.log"))


def miss(method, path):
    with open(MISS_LOG, "a") as f:
        f.write(f"{method} {path}\n")


def status(code, text, sub=""):
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<ResponseStatus {isapi_common.NS}>'
            f'<requestURL>{escape(sub)}</requestURL><statusCode>{code}</statusCode>'
            f'<statusString>{escape(text)}</statusString></ResponseStatus>')


# --- Security > Authentication (webCertificate / RTSPCertificate), trwale w /data/auth.json ---
_AUTH_F = os.path.join(os.environ.get("DATA_DIR_IN", "/data"), "auth.json")
def _auth_get():
    try:
        import json as _j
        return _j.load(open(_AUTH_F))
    except Exception:
        return {}
def _auth_set(k, v):
    import json as _j
    d = _auth_get(); d[k] = v
    try:
        _j.dump(d, open(_AUTH_F, "w"))
    except Exception:
        pass
_SEC_NS = 'xmlns="http://www.std-cgi.com/ver20/XMLSchema" version="1.0"'
def _auth_xml(path):
    d = _auth_get()
    if path == "/ISAPI/Security/webCertificate":
        return '<?xml version="1.0" encoding="UTF-8"?>\n<WebCertificate %s><CertificateType>%s</CertificateType></WebCertificate>' % (_SEC_NS, d.get("web", "digest/basic"))
    if path == "/ISAPI/Security/RTSPCertificate":
        return '<?xml version="1.0" encoding="UTF-8"?>\n<RTSPCertificate %s><certificateType>%s</certificateType></RTSPCertificate>' % (_SEC_NS, d.get("rtsp", "digest/basic"))
    if path == "/ISAPI/Security/RTSPCertificate/capabilities":
        return '<?xml version="1.0" encoding="UTF-8"?>\n<RTSPCertificateCap %s><certificateType opt="digest,digest/basic" def="digest">%s</certificateType></RTSPCertificateCap>' % (_SEC_NS, d.get("rtsp", "digest/basic"))
    if path == "/ISAPI/Security/capabilities":
        return ('<?xml version="1.0" encoding="UTF-8"?>\n<SecurityCap %s><supportUserLock>false</supportUserLock>'
                '<WebCertificateCap><CertificateType opt="digest,digest/basic">%s</CertificateType></WebCertificateCap></SecurityCap>') % (_SEC_NS, d.get("web", "digest/basic"))
    return None


def browser_native_passthrough_enabled():
    import serversettings
    return serversettings.browser_native_passthrough()


class H(BaseHTTPRequestHandler):

    def _send(self, code, body, ctype="application/xml; charset=UTF-8", extra=None):
        b = body.encode() if isinstance(body, str) else body
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True      # klient (np. HA) zamknal polaczenie przed koncem odpowiedzi - to nie blad

    def _auth(self):
        """Digest 401 dla klientow API (np. HA hikvision_next); panel (cookie WebSession), loopback i /SDK, sessionLogin - bez wymuszania."""
        path = urlparse(self.path).path
        if path.startswith("/poc/hook/intercom/"):   # push z domofonu (httpHosts): bez Digest, IP kamery sprawdza handler
            self._level = auth.VIEWER if hasattr(auth, "VIEWER") else 0
            return True
        poc = path.startswith("/poc/") and path not in ("/poc/login", "/poc/logout", "/poc/me", "/poc/setup")
        if not (path.startswith("/ISAPI/") or poc) or path.startswith("/ISAPI/Security/sessionLogin") or os.environ.get("POC_NO_DIGEST"):
            return True
        ck = self.headers.get("Cookie") or ""
        self._level = auth.ADMIN
        ws = re.search(r"(?:^|;\s*)WebSession=([^;\s]+)", ck)
        if self.client_address[0] == "127.0.0.1" or (ws and ws.group(1) in isapi_common.State.sessions):   # sid wydany przez sessionLogin
            return True
        un = uiauth.valid(ck)
        if un:
            return self._lvl(un, path)
        if poc and self.headers.get("X-UI") and not self.headers.get("Authorization"):   # fetch z nowego UI: 401 bez okna Digest
            self._send(401, json.dumps({"error": "unauthorized"}), "application/json")
            return False
        ah = self.headers.get("Authorization") or ""
        if ah.startswith("Basic "):
            import base64
            try:
                un, _, pw = base64.b64decode(ah[6:]).decode().partition(":")
                return self._lvl(un, path) if auth.check(un, pw) else self._deny()
            except Exception:
                return self._deny()
        if ah.startswith("Digest "):
            a = dict(re.findall(r'(\w+)="?([^",]*)"?', ah[7:]))
            au = auth.get(a.get("username", ""))
            if au and a.get("nonce") in isapi_common.State.nonces:
                h = lambda x: hashlib.md5(x.encode()).hexdigest()
                ha1 = h(f"{au['name']}:{a.get('realm','')}:{au['password']}")
                ha2 = h(f"{self.command}:{a.get('uri','')}")
                exp = h(f"{ha1}:{a['nonce']}:{a.get('nc','')}:{a.get('cnonce','')}:{a.get('qop','')}:{ha2}") if a.get("qop") else h(f"{ha1}:{a['nonce']}:{ha2}")
                if exp == a.get("response"):
                    return self._lvl(au["name"], path)
        return self._deny()

    _VIEWER_POST = ("/search", "dailyDistribution", "/poc/logout")

    def _lvl(self, name, path):
        """Ustawia poziom konta; Viewer: tylko odczyt (GET) + wyszukiwanie nagran, reszta 403."""
        u = auth.get(name)
        self._level = u["level"] if u else auth.VIEWER
        self._user = name
        if self._level == auth.VIEWER and self.command not in ("GET", "HEAD") and not any(x in path for x in self._VIEWER_POST):
            self._send(403, status(4, "Forbidden", path))
            return False
        return True

    def _deny(self):
        n = secrets.token_hex(16)
        isapi_common.State.nonces.add(n)
        if len(isapi_common.State.nonces) > 500:
            isapi_common.State.nonces.clear(); isapi_common.State.nonces.add(n)
        self._send(401, status(4, "Unauthorized", urlparse(self.path).path),
                   extra={"WWW-Authenticate": f'Digest realm="NVR-PoC", qop="auth", nonce="{n}", opaque="poc", algorithm=MD5'})
        return False

    def _plain_redirect(self, path):
        """HTTP -> HTTPS dla przegladarki (nie dla ISAPI/SDK/poc API) gdy wlaczone w System > SSL."""
        import ssl as _ssl
        if isinstance(self.connection, _ssl.SSLSocket) or not (path == "/" or path.startswith(("/ui", "/doc/"))):
            return False
        cfg = conf.load("tls.json", {}) or {}
        if not cfg.get("redirect"):
            return False
        host = (self.headers.get("Host") or "").split(":")[0] or "localhost"
        self._send(302, b"", "text/plain", {"Location": "https://%s:%d%s" % (host, int(cfg.get("port") or os.environ.get("HTTPS_PORT") or 8444), self.path)})
        return True

    def _chpath(self, path):
        """Numeracja kanalow ISAPI (1..N) dotyczy klientow zewnetrznych; panel WWW (cookie sesji) uzywa id kamer."""
        return path if uiauth.valid(self.headers.get("Cookie")) else cams.isapi_path_in(path)

    def do_GET(self):
        if self._plain_redirect(urlparse(self.path).path):
            return
        if not self._auth():
            return
        if self.path == "/poc/tls":
            import tls
            return self._send(200, json.dumps(tls.info()), "application/json")
        if self.path == "/poc/mqtt":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            return self._send(200, json.dumps(mqttha.get_config()), "application/json")
        if self.path == "/poc/push/key":
            import pwa, ssl as _ssl
            return self._send(200, json.dumps({"key": pwa.public_key(), "subs": len(pwa.subs()), "https": isinstance(self.connection, _ssl.SSLSocket)}), "application/json")
        if self.path.startswith("/poc/alarms"):
            import sqlite3
            try:
                c = _dbm.connect(os.path.join(playback.REC_DIR, "events.db"))
                rows = c.execute("SELECT cam,type,start,end FROM ev WHERE end>? OR start>? ORDER BY start DESC LIMIT 20",
                                 (time.time() - 3600, time.time() - 3600)).fetchall()
            except Exception:
                rows = []
            return self._send(200, json.dumps({"now": time.time(), "ev": [list(r) + [time.strftime("%H:%M:%S", time.localtime(r[2]))] for r in rows]}), "application/json")
        u = urlparse(self.path)
        u = u._replace(path=self._chpath(u.path))
        if u.path == "/":
            return self._send(302, b"", "text/plain", {"Location": "/ui/"})
        if u.path.startswith("/ui/") or u.path == "/ui":
            return self._ui(u.path)
        if u.path.startswith("/app/") or u.path == "/app":
            return self._pwa(u.path)
        if u.path == "/poc/setup":   # czy panel czeka na utworzenie administratora (bez uwierzytelnienia)
            return self._send(200, json.dumps({"needed": not auth.configured()}), "application/json")
        if u.path == "/poc/me":
            un = uiauth.valid(self.headers.get("Cookie"))
            u = auth.get(un) if un else None
            return self._send(200, json.dumps({"user": un if u else None, "level": u["level"] if u else None}), "application/json")
        if u.path == "/poc/backup":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import backup
            fn, data = backup.export(parse_qs(u.query).get("events") == ["1"], os.environ.get("NVR_BUILD", "dev"))
            return self._send(200, data, "application/gzip", {"Content-Disposition": 'attachment; filename="%s"' % fn})
        if u.path == "/poc/server":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import serversettings
            return self._send(200, json.dumps(serversettings.get_config()), "application/json")
        if u.path == "/poc/ntp":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import ntpd
            return self._send(200, json.dumps(ntpd.status()), "application/json")
        if u.path == "/poc/users":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            return self._send(200, json.dumps({"users": auth.public()}), "application/json")
        if u.path == "/poc/resources":
            return self._send(200, poc_api.resources_json(), "application/json")
        m = re.fullmatch(r"/poc/camera/(\d+)", u.path)
        if m:   # dane kamery do edycji (bez hasla)
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            c = cams.get_cam(int(m.group(1)))
            if not c:
                return self._send(404, json.dumps({"error": "no such camera"}), "application/json")
            return self._send(200, json.dumps({k: c.get(k) for k in ("id", "name", "ip", "port", "user", "rtsp_main", "rtsp_sub", "proto")} | {"has_password": bool(c.get("password"))}), "application/json")
        if u.path == "/poc/status":
            return self._send(200, poc_api.status_json(), "application/json")
        if u.path == "/poc/logs/export":
            import diag
            dbg = parse_qs(u.query).get("debug", ["0"])[0] in ("1", "true", "yes")
            if dbg and self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            body = diag.export_zip(dbg)
            self.send_response(200); self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", 'attachment; filename="catvision-%s-%s.zip"' % ("debug" if dbg else "logs", time.strftime("%Y%m%d-%H%M%S")))
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        if u.path == "/poc/logs":
            q = parse_qs(u.query)
            try:
                n = max(10, min(5000, int(q.get("n", ["500"])[0])))
            except ValueError:
                n = 500
            return self._send(200, poc_api.logs_text(n, q.get("svc", [""])[0], q.get("q", [""])[0]), "text/plain; charset=utf-8")
        if u.path == "/poc/about":
            return self._send(200, poc_api.about_json(), "application/json")
        if u.path == "/poc/faces" or u.path.startswith("/poc/faces/"):
            try:
                c = _dbm.connect(os.path.join(playback.REC_DIR, "events.db"))
                c.execute("CREATE TABLE IF NOT EXISTS faces(id INTEGER PRIMARY KEY, cam INTEGER, ts REAL, path TEXT, ev_type TEXT)")
                if u.path == "/poc/faces":
                    q = {k: v[0] for k, v in parse_qs(u.query).items()}
                    w, a = ["1"], []
                    if q.get("cam"): w.append("cam=?"); a.append(int(q["cam"]))
                    if q.get("from"): w.append("ts>=?"); a.append(float(q["from"]))
                    if q.get("to"): w.append("ts<=?"); a.append(float(q["to"]))
                    if q.get("before_id"): w.append("id<?"); a.append(int(q["before_id"]))
                    rows = c.execute("SELECT id,cam,ts,ev_type FROM faces WHERE " + " AND ".join(w) + " ORDER BY id DESC LIMIT ?", a + [min(int(q.get("limit", 60)), 200)]).fetchall()
                    return self._send(200, json.dumps({"faces": [{"id": r[0], "cam": r[1], "ts": r[2], "type": r[3]} for r in rows]}), "application/json")
                fid = int(re.fullmatch(r"/poc/faces/(\d+)\.jpg", u.path).group(1))
                r = c.execute("SELECT path FROM faces WHERE id=?", (fid,)).fetchone()
                return self._send(200, open(r[0], "rb").read(), "image/jpeg", {"Cache-Control": "max-age=86400"}) if r else self._send(404, "", "text/plain")
            except Exception as e:
                return self._send(400, json.dumps({"error": str(e)}), "application/json")
        if u.path == "/poc/ptz":
            import ptz
            return self._send(200, json.dumps({"ptz": [ptz.status(c) for c in ptz.list_ptz()]}), "application/json")
        if u.path in ("/poc/intercom", "/poc/intercom/history"):
            import intercom
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path == "/poc/intercom":
                    return self._send(200, json.dumps({"intercoms": [dict(intercom.status(c), **intercom.info(c), name=(cams.get_cam(c) or {}).get("name", "")) for c in intercom.list_intercoms()]}), "application/json")
                return self._send(200, json.dumps(intercom.history(int(q.get("cam", "0")), int(q.get("n", "30")))), "application/json")
            except (ValueError, TypeError) as e:
                return self._send(400, json.dumps({"error": str(e)}), "application/json")
        if u.path == "/poc/events":
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                return self._send(200, poc_api.events_json(q.get("cam"), q.get("type"), q.get("from"), q.get("to"), q.get("before_id"), q.get("limit", 50)), "application/json")
            except Exception as e:
                return self._send(400, json.dumps({"error": str(e)}), "application/json")
        if u.path == "/poc/timeline":
            q = parse_qs(u.query)
            try:
                return self._send(200, poc_api.timeline_json(int(q["cam"][0]), q["day"][0]), "application/json")
            except Exception:
                return self._send(400, '{"error":"cam, day=YYYY-MM-DD"}', "application/json")
        if u.path == "/poc/export":
            q = parse_qs(u.query)
            try:
                cam, a, b = int(q["cam"][0]), float(q["from"][0]), float(q["to"][0])
                assert 0 < b - a <= 3600
            except Exception:
                return self._send(400, '{"error":"cam, from, to (epoch), max 3600 s"}', "application/json")
            f = poc_api.export_mp4(cam, a, b)
            if not f:
                return self._send(404, '{"error":"no recording"}', "application/json")
            try:
                sz = os.path.getsize(f)
                nm = "cam%d_%s.mp4" % (cam, time.strftime("%Y%m%d_%H%M%S", time.localtime(a)))
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4"); self.send_header("Content-Length", str(sz))
                self.send_header("Content-Disposition", 'attachment; filename="%s"' % nm)
                self.end_headers()
                with open(f, "rb") as fh:
                    while True:
                        d = fh.read(1 << 20)
                        if not d: break
                        self.wfile.write(d)
            finally:
                os.unlink(f)
            return
        if u.path == "/poc/storage":
            return self._send(200, storage.status_json(), "application/json")
        if u.path == "/poc/enabled":
            return self._send(200, poc_api.enabled_json(), "application/json")
        if u.path == "/poc/auth":
            return self._send(200, poc_api.auth_json(), "application/json")
        if u.path == "/poc/capabilities":
            return self._send(200, poc_api.caps_json(), "application/json")
        if u.path == "/ISAPI/Security/sessionLogin/capabilities":
            q = parse_qs(u.query)
            if not auth.get(q.get("username", [""])[0]):
                return self._send(401, status(4, "Unauthorized", u.path))
            sid = secrets.token_hex(32)
            ch = secrets.token_hex(16)
            isapi_common.State.pending[sid] = ch
            xml = (f'<?xml version="1.0" encoding="UTF-8"?>\n<SessionLoginCap {isapi_common.NS}>'
                   f'<sessionID>{sid}</sessionID><challenge>{ch}</challenge>'
                   f'<iterations>{isapi_common.ITERATIONS}</iterations>'
                   f'<isIrreversible>{str(isapi_common.IRREVERSIBLE).lower()}</isIrreversible>'
                   f'<salt>{isapi_common.State.salt}</salt></SessionLoginCap>')
            return self._send(200, xml)
        ax = _auth_xml(u.path)
        if ax:
            return self._send(200, ax)
        if u.path == "/ISAPI/System/Holidays":
            return self._send(200, conf.load("holidays.json").get("xml") or isapi_common.STATIC[u.path]())
        if u.path == "/ISAPI/Event/notification/alertStream":
            # NVR-owy alertStream: hikvision_next (HA) czyta stad zdarzenia ze wszystkich kanalow (multipart/mixed, jak prawdziwy NVR)
            self.send_response(200); self.send_header("Content-Type", "multipart/mixed; boundary=boundary")
            self.send_header("Connection", "keep-alive"); self.end_headers()
            self.close_connection = True
            try:
                self.wfile.flush()
                self.connection.settimeout(None)
                import events; events.alert_stream_serve(self.wfile, self.connection.getsockname()[0], str(self.server.server_address[1]))
            except OSError:
                pass
            return
        if u.path in isapi_common.STATIC:
            return self._send(200, isapi_common.STATIC[u.path]())
        d = dynamic(u.path, u.query)
        if d:
            return self._send(*d) if isinstance(d, tuple) else self._send(200, d)
        if u.path in REAL:
            return self._send(200, REAL[u.path])
        if u.path in REAL404:
            return self._send(404, "Not Found", "text/plain")
        m = re.match(r"^/ISAPI/(?:Streaming|ContentMgmt/StreamingProxy)/channels/(\d+)/picture$", u.path)
        if m:
            import rtsp
            try:
                jpg = rtsp.snapshot(int(m.group(1)))
            except Exception:
                jpg = None
            return self._send(200, jpg, "image/jpeg") if jpg else self._send(503, status(4, "No picture", u.path))
        m = re.match(r"^/ISAPI/ContentMgmt/InputProxy/channels/(\d+)/status$", u.path)
        if m:
            c = cams.get_cam(int(m.group(1)))
            return self._send(200, cams.xml_status_one(c) if c else status(4, "Invalid channel", u.path)) if c else self._send(404, "Not Found", "text/plain")
        if u.path == "/ISAPI/Traffic/capabilities":
            return self._send(200, '<?xml version="1.0" encoding="UTF-8" ?>\n<TrafficCap version="1.0" xmlns="urn:psialliance-org"><plateCap><supCustomStateOrProvince>true</supCustomStateOrProvince><isSupportPlateList>true</isSupportPlateList><plateListNum>2048</plateListNum><plateMaskLen>32</plateMaskLen></plateCap></TrafficCap>')
        if re.match(r"^/ISAPI/(Traffic/channels/\d+/(vehicleDetect|cameraInfo|picParam)|Event/(triggers|schedules/(vehicledetects|blackList|whiteList))/(vehicledetection|blackList|whiteList)-\d+)", u.path):
            # prawdziwy NVR: 403 notSupport
            return self._send(403, ('<?xml version="1.0" encoding="UTF-8"?>\n<ResponseStatus %s><requestURL>%s</requestURL><statusCode>4</statusCode>'
                '<statusString>Invalid Operation</statusString><subStatusCode>notSupport</subStatusCode></ResponseStatus>') % (isapi_common.NS, escape(u.path)))
        if UNSUPPORTED.match(u.path):
            return self._send(404, status(4, "Not Supported", u.path))
        if u.path.startswith("/ISAPI/") or u.path.startswith("/SDK/"):
            miss("GET", self.path)
            return self._send(501, status(4, "Not Implemented (PoC)", u.path))
        return self._static(u.path)

    def do_POST(self):
        if not self._auth():
            return
        u = urlparse(self.path)
        u = u._replace(path=self._chpath(u.path))
        n = int(self.headers.get("Content-Length") or 0)
        if u.path.startswith("/poc/hook/intercom/"):
            import intercom
            try:
                cid = int(u.path.rsplit("/", 1)[1]); c = cams.get_cam(cid)
                if not c or c.get("ip") != self.client_address[0]:
                    return self._send(403, "forbidden", "text/plain")
                intercom.on_hook(cid, self.headers, self.rfile.read(min(n, 4 * 1024 * 1024)))
            except (ValueError, IndexError):
                return self._send(400, "bad", "text/plain")
            return self._send(200, "OK", "text/plain")
        if u.path == "/poc/restore":   # binarny upload tar.gz, tylko admin
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            if n > 256 * 1024 * 1024:
                return self._send(413, json.dumps({"error": "too large"}), "application/json")
            import backup
            try:
                done = backup.restore(self.rfile.read(n))
            except ValueError as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
            self._send(200, json.dumps({"restored": done, "restarting": True}), "application/json")
            def _bye():
                time.sleep(1.5); os.kill(1, 15)   # aio konczy prace -> Docker (restart: unless-stopped) startuje kontener z nowa konfiguracja
            threading.Thread(target=_bye, daemon=True).start()
            return
        if u.path in ("/poc/mqtt", "/poc/mqtt/test"):   # konfiguracja MQTT w panelu (zamiast env); haslo nigdy nie wraca do przegladarki
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            try:
                j = json.loads(self.rfile.read(n) or b"{}")
                if u.path.endswith("/test"):
                    err = mqttha.test(j)
                    return self._send(200, json.dumps({"ok": err is None, "error": err}), "application/json")
                mqttha.set_config(j)
            except (ValueError, TypeError) as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
            except Exception as ex:   # zadna awaria nie moze zrywac polaczenia ("Failed to fetch" w panelu) - zwracamy tresc bledu
                import traceback; traceback.print_exc()
                return self._send(500, json.dumps({"error": "%s: %s" % (type(ex).__name__, ex)}), "application/json")
            return self._send(200, json.dumps(dict(mqttha.get_config(), ok=True)), "application/json")
        if u.path == "/poc/server":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import serversettings
            try:
                cfg = serversettings.set_config(json.loads(self.rfile.read(n) or b"{}"))
            except Exception as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
            return self._send(200, json.dumps(cfg), "application/json")
        if u.path in ("/poc/ntp", "/poc/ntp/apply"):   # serwer NTP w NVR + wymuszenie serwera NTP w kamerach
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import ntpd
            try:
                if u.path.endswith("/apply"):
                    ntpd.apply_all()
                else:
                    j = json.loads(self.rfile.read(n) or b"{}")
                    cfg = ntpd.set_config(j)
                    if j.get("apply"):
                        ntpd.apply_all()
            except (ValueError, TypeError) as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
            return self._send(200, json.dumps(ntpd.status()), "application/json")
        if u.path == "/poc/tls":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import tls
            try:
                j = json.loads(self.rfile.read(n) or b"{}")
                restart = False
                if j.get("cert"):
                    tls.install(j["cert"], j.get("key") or ""); restart = True
                cfg = conf.load("tls.json", {}) or {}
                if "redirect" in j: cfg["redirect"] = bool(j["redirect"])
                if j.get("port"):
                    pt = int(j["port"])
                    if not 1 <= pt <= 65535: raise ValueError("bad port")
                    cfg["port"] = pt
                conf.save("tls.json", cfg)
            except (ValueError, TypeError) as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
            self._send(200, json.dumps({"ok": True, "restarting": restart}), "application/json")
            if restart:
                threading.Thread(target=lambda: (time.sleep(1.5), os.kill(1, 15)), daemon=True).start()
            return
        body = self.rfile.read(n).decode(errors="replace")
        if u.path == "/poc/intercom/talk":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import intercom
            try:
                j = json.loads(body or "{}"); cid = int(j.get("cam"))
                if cid not in intercom.list_intercoms():
                    raise ValueError("not an intercom")
                return self._send(200, json.dumps(intercom.talk(cid, str(j.get("op", "")), j.get("d"))), "application/json")
            except (ValueError, TypeError) as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
        if u.path in ("/poc/push/subscribe", "/poc/push/unsubscribe", "/poc/push/test"):
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import pwa
            try:
                j = json.loads(body or "{}")
                if u.path.endswith("/subscribe") and not u.path.endswith("/unsubscribe"):
                    n = pwa.add(j.get("sub"), getattr(self, "_user", ""), str(j.get("ua", "")))
                    return self._send(200, json.dumps({"ok": True, "subs": n}), "application/json")
                if u.path.endswith("/unsubscribe"):
                    return self._send(200, json.dumps({"ok": True, "removed": pwa.remove(str(j.get("endpoint", "")))}), "application/json")
                cid = int(j.get("cam") or 0)
                return self._send(200, json.dumps({"ok": True, "codes": pwa.notify({"title": "Test powiadomień", "body": "Powiadomienia z domofonu działają", "cam": cid, "tag": "test", "ts": int(time.time())})}), "application/json")
            except (ValueError, TypeError) as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
        if u.path == "/poc/intercom/act":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import intercom
            try:
                j = json.loads(body or "{}"); cid = int(j.get("cam"))
                if cid not in intercom.list_intercoms():
                    raise ValueError("not an intercom")
                r = intercom.act(cid, str(j.get("act", "")))
                return self._send(200 if r.get("ok") else 502, json.dumps(r), "application/json")
            except (ValueError, TypeError) as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
        if u.path == "/poc/pwa/lock":   # PWA: otworz zamek HA (lock.salon_nuki_bt_lock) przez MQTT -> automatyzacja HA (bez tokenu HA w NVR)
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            mqttha.publish("catvision/pwa_lock/open", "PRESS")
            print("pwa lock open", getattr(self, "_user", ""), flush=True)
            return self._send(200, json.dumps({"ok": True}), "application/json")
        if u.path == "/poc/intercom/courier":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import intercom
            try:
                cid = int(json.loads(body or "{}").get("cam"))
                if cid not in intercom.list_intercoms():
                    raise ValueError("not an intercom")
                return self._send(200, json.dumps(intercom.courier_async(cid)), "application/json")
            except (ValueError, TypeError) as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
        if u.path == "/poc/ptz":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import ptz
            try:
                r = ptz.api(json.loads(body or "{}"))
                return self._send(200 if r.get("ok") else 502, json.dumps(r), "application/json")
            except (ValueError, TypeError) as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
        if u.path in ("/poc/intercom/door", "/poc/intercom/call"):
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import intercom
            try:
                j = json.loads(body or "{}"); cid = int(j.get("cam"))
                if cid not in intercom.list_intercoms():
                    raise ValueError("not an intercom")
                r = intercom.door(cid, int(j.get("door", 1)), str(j.get("cmd", "open"))) if u.path.endswith("/door") else intercom.call(cid, str(j.get("cmd", "")))
                return self._send(200 if r.get("ok") else 502, json.dumps(r), "application/json")
            except (ValueError, TypeError) as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
        if u.path in ("/poc/isapi/probe", "/poc/isapi/add"):   # reczne dodanie kamery Hikvision/ISAPI; haslo tylko w body
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            try:
                j = json.loads(body or "{}")
                host, port, rport = str(j.get("host", "")).strip(), int(j.get("port") or 80), int(j.get("rtsp_port") or 554)
                user, pw = str(j.get("user", "")), str(j.get("pass", ""))
                if not re.fullmatch(r"[A-Za-z0-9.\-]{1,100}", host) or not (1 <= port <= 65535 and 1 <= rport <= 65535):
                    raise ValueError("bad host/port")
                import urllib.request as _ur, urllib.error as _ue
                pm = _ur.HTTPPasswordMgrWithDefaultRealm(); pm.add_password(None, "http://%s:%d/" % (host, port), user, pw)
                op = _ur.build_opener(_ur.HTTPDigestAuthHandler(pm), _ur.HTTPBasicAuthHandler(pm))
                try:
                    x = op.open("http://%s:%d/ISAPI/System/deviceInfo" % (host, port), timeout=6).read().decode(errors="replace")
                except _ue.HTTPError as ex:
                    raise OSError("camera answered HTTP %d%s" % (ex.code, " (wrong login?)" if ex.code == 401 else ""))
                except (_ue.URLError, OSError) as ex:
                    raise OSError("cannot reach camera: %s" % (getattr(ex, "reason", ex),))
                g = lambda t: (re.search(r"<%s>([^<]*)</%s>" % (t, t), x) or [None, ""])[1]
                r = {"info": {"model": g("model"), "serial": g("serialNumber"), "firmware": g("firmwareVersion")}}
                if not r["info"]["model"]:
                    raise OSError("not a Hikvision ISAPI device")
                if u.path.endswith("/add"):
                    r["id"] = cams.add_cam(str(j.get("name") or r["info"]["model"] or host), host, rport, user, pw, "", "", proto="ISAPI")
                return self._send(200, json.dumps(r), "application/json")
            except (ValueError, TypeError) as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
            except OSError as ex:
                return self._send(502, json.dumps({"error": str(ex)}), "application/json")
        if u.path in ("/poc/onvif/probe", "/poc/onvif/add"):   # hasło tylko w body JSON, nigdy w logach/URL
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import onvif
            try:
                j = json.loads(body or "{}")
                host, port = str(j.get("host", "")).strip(), int(j.get("port") or 80)
                if not re.fullmatch(r"[A-Za-z0-9.\-]{1,100}", host):
                    raise ValueError("bad host")
                r = onvif.probe(host, port, str(j.get("user", "")), str(j.get("pass", "")))
                if u.path.endswith("/add"):
                    if not r["main"]:
                        raise onvif.OnvifError("camera returned no stream")
                    from urllib.parse import urlparse as _up
                    rp = _up(r["main"]["uri"]).port or 554
                    cid = cams.add_cam(str(j.get("name") or r["info"]["model"] or host), host, rp, str(j.get("user", "")), str(j.get("pass", "")),
                                       r["main"]["uri"], (r["sub"] or r["main"])["uri"], proto="ONVIF")
                    r["id"] = cid
                return self._send(200, json.dumps(r), "application/json")
            except (ValueError, TypeError) as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
            except onvif.OnvifError as ex:
                return self._send(502, json.dumps({"error": str(ex)}), "application/json")
        if u.path == "/poc/setup":   # jednorazowo: pierwszy administrator ustawiany w panelu, potem 409
            ip = self.client_address[0]
            try:
                j = json.loads(body or "{}")
            except ValueError:
                j = {}
            if auth.configured():
                return self._send(409, json.dumps({"error": "already configured"}), "application/json")
            err = auth.setup(str(j.get("user", "")), j.get("password", ""))
            if err:
                return self._send(400, json.dumps({"error": err}), "application/json")
            print("ui setup: utworzono administratora z", ip, flush=True)
            return self._send(200, json.dumps({"user": j["user"], "level": auth.ADMIN}), "application/json",
                              {"Set-Cookie": uiauth.cookie_header(uiauth.make(j["user"]))})
        if u.path == "/poc/login":
            ip = self.client_address[0]
            time.sleep(uiauth.throttle(ip))
            try:
                j = json.loads(body or "{}")
            except ValueError:
                j = {}
            lvl = uiauth.check_login(j.get("user", ""), j.get("password", ""))
            if not lvl:
                uiauth.failed(ip)
                print("ui login: bledne dane z", ip, flush=True)
                return self._send(401, json.dumps({"error": "bad credentials"}), "application/json")
            uiauth.ok(ip)
            return self._send(200, json.dumps({"user": j["user"], "level": lvl}), "application/json",
                              {"Set-Cookie": uiauth.cookie_header(uiauth.make(j["user"], 30 * 86400 if j.get("remember") else uiauth.TTL), 30 * 86400 if j.get("remember") else uiauth.TTL)})
        if u.path == "/poc/logout":
            return self._send(200, "{}", "application/json", {"Set-Cookie": uiauth.cookie_header("", 0)})
        if u.path == "/poc/storage/adopt":
            k = parse_qs(u.query).get("disk", [""])[0]
            if not storage.adopt(k):
                return self._send(404, json.dumps({"error": "unknown disk"}), "application/json")
            return self._send(200, storage.status_json(), "application/json")
        m = re.match(r"^/poc/camera/(\d+)/name$", u.path)
        if m:   # zmiana nazwy kamery (tylko admin)
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            try:
                nm = str(json.loads(body or "{}").get("name", "")).strip()[:64]
            except ValueError:
                nm = ""
            if not nm:
                return self._send(400, json.dumps({"error": "empty name"}), "application/json")
            if not cams.set_name(int(m.group(1)), nm):
                return self._send(404, "no such camera", "text/plain")
            print("camera %s renamed" % m.group(1), flush=True)
            return self._send(200, json.dumps({"id": int(m.group(1)), "name": nm}), "application/json")
        m = re.match(r"^/poc/camera/(\d+)/edit$", u.path)
        if m:   # edycja danych kamery (tylko admin); puste haslo = bez zmiany
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            cid = int(m.group(1)); old = cams.get_cam(cid)
            if not old:
                return self._send(404, json.dumps({"error": "no such camera"}), "application/json")
            try:
                j = json.loads(body or "{}"); g = lambda k, d="": str(j.get(k, d) if j.get(k) is not None else d).strip()
                nm, ip, port = g("name")[:64], g("ip", old.get("ip") or ""), int(g("port", old.get("port") or 554) or 554)
            except (ValueError, TypeError):
                return self._send(400, json.dumps({"error": "bad request"}), "application/json")
            if not nm or not ip or not 0 < port < 65536:
                return self._send(400, json.dumps({"error": "name, address and a valid port are required"}), "application/json")
            cams.add_cam(nm, ip, port, g("user", old.get("user") or ""), str(j.get("password") or ""), g("rtsp_main", old.get("rtsp_main") or ""),
                         g("rtsp_sub", old.get("rtsp_sub") or ""), cid=cid, proto=old.get("proto") or "")
            __import__("threading").Thread(target=camproxy.cap_probe, args=(cid,), daemon=True).start()
            print("camera %d edited" % cid, flush=True)
            return self._send(200, json.dumps({"id": cid}), "application/json")
        m = re.match(r"^/poc/camera/(\d+)/enabled$", u.path)
        if m:   # Activate / Deactivate kamery (tymczasowe wylaczenie)
            on = body.strip().lower() in ("1", "true", "on")
            if not cams.set_enabled(int(m.group(1)), on):
                return self._send(404, "no such camera", "text/plain")
            print("camera %s %s" % (m.group(1), "activated" if on else "deactivated"), flush=True)
            import threading, events
            threading.Thread(target=(events.mqtt_announce if on else events.mqtt_purge_cam), args=(() if on else (int(m.group(1)),)), daemon=True).start()
            return self._send(200, json.dumps({"id": int(m.group(1)), "enabled": on}), "application/json")
        m = re.match(r"^/ISAPI/ContentMgmt/record/tracks/(\d+)/dailyDistribution$", u.path)
        if m:
            return self._send(200, playback.daily(m.group(1), body))
        if u.path == "/ISAPI/System/Network/mailing/test":
            return self._send(200, status(1, "OK", u.path).replace("</ResponseStatus>", "<errorDescription>%s</errorDescription></ResponseStatus>" % mailer.test(body)))
        if u.path == "/ISAPI/ContentMgmt/search":
            return self._send(200, playback.search(body, self.headers.get("Host", "x").split(":")[0]))
        if u.path == "/ISAPI/Security/sessionLogin":
            g = lambda t: (re.search(rf"<{t}>(.*?)</{t}>", body, re.S) or [None, ""])[1]
            sid, user, pw = g("sessionID"), g("userName"), g("password")
            ch = isapi_common.State.pending.pop(sid, None)
            au = auth.get(user)
            ok = ch and au and secrets.compare_digest(
                pw, isapi_common.encode_pwd(au["password"], ch, user, isapi_common.State.salt, isapi_common.ITERATIONS, isapi_common.IRREVERSIBLE))
            if not ok:
                return self._send(401, status(4, "Invalid credentials", u.path))
            isapi_common.State.sessions.add(sid)
            xml = (f'<?xml version="1.0" encoding="UTF-8"?>\n<SessionLogin {isapi_common.NS}>'
                   f'<statusValue>200</statusValue><statusString>OK</statusString>'
                   f'<sessionID>{sid}</sessionID></SessionLogin>')
            return self._send(200, xml, extra={"Set-Cookie": f"WebSession={sid}; Path=/"})
        if u.path == "/ISAPI/ContentMgmt/InputProxy/sourceCapability":
            return self._send(200, isapi_common._x("sourceCapability", "<videoInputNums>1</videoInputNums>"))
        if u.path == "/ISAPI/ContentMgmt/InputProxy/channels":
            try:
                c = cams.parse_channel(body)
                cid = cams.add_cam(c["name"], c["ip"], c["port"], c["user"], c["password"], cid=c["cid"], rtsp_main=c["rtsp_main"], rtsp_sub=c["rtsp_sub"], proto=c["proto"])
                threading.Thread(target=camproxy.cap_probe, args=(cid,), daemon=True).start()
            except Exception as e:
                return self._send(400, status(5, f"Bad XML: {e}", u.path))
            return self._send(200, status(1, "OK", u.path))
        r = storage.handle("POST", u.path, body) or (None if "dailyDistribution" in u.path or u.path.endswith("/search") else storage.tracks_handle("POST", u.path, body) or storage.snap_handle("POST", u.path, body))
        if r:
            return self._send(*r)
        r = camproxy.smart_proxy("POST", u.path, u.query, body)
        if r:
            return self._send(*r)
        miss("POST", self.path)
        return self._send(501, status(4, "Not Implemented (PoC)", u.path))

    def do_DELETE(self):
        if not self._auth():
            return
        u = urlparse(self.path)
        u = u._replace(path=self._chpath(u.path))
        m = re.fullmatch(r"/poc/users/([^/]+)", u.path)
        if m:
            from urllib.parse import unquote
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            if not auth.delete_viewer(unquote(m.group(1))):
                return self._send(404, json.dumps({"error": "no such viewer"}), "application/json")
            return self._send(200, json.dumps({"users": auth.public()}), "application/json")
        m = re.fullmatch(r"/poc/camera/(\d+)", u.path)
        if m:   # usuniecie kamery + nagran i danych (tylko admin)
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import camdata
            if not camdata.purge(int(m.group(1))):
                return self._send(404, json.dumps({"error": "no such camera"}), "application/json")
            print("camera %s deleted with data" % m.group(1), flush=True)
            return self._send(200, json.dumps({"deleted": int(m.group(1))}), "application/json")
        m = isapi_common.RE_PROXY.match(u.path)
        if m:
            try:
                import events; events.mqtt_purge_cam(int(m.group(1)))   # usuniecie kamery = usuniecie encji z HA
            except Exception as ex:
                print("purge", ex, flush=True)
            cams.del_cam(int(m.group(1)))
            return self._send(200, status(1, "OK", u.path))
        r = camproxy.smart_proxy("DELETE", u.path, u.query)
        if r:
            return self._send(*r)
        miss("DELETE", self.path)
        return self._send(501, status(4, "Not Implemented (PoC)", u.path))

    def do_PUT(self):
        if not self._auth():
            return
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode(errors="replace")
        u = urlparse(self.path)
        u = u._replace(path=self._chpath(u.path))
        m = re.fullmatch(r"/poc/users/([^/]+)", u.path)
        if m:
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            try:
                j = json.loads(body or "{}")
            except ValueError:
                j = {}
            from urllib.parse import unquote
            err = auth.set_user(unquote(m.group(1)), j.get("password"), auth.VIEWER)
            if err:
                return self._send(400, json.dumps({"error": err}), "application/json")
            print("auth: zmiana konta", unquote(m.group(1)), "przez", getattr(self, "_user", "?"), flush=True)
            return self._send(200, json.dumps({"users": auth.public()}), "application/json")
        if u.path == "/ISAPI/System/Holidays":
            conf.put("holidays.json", "xml", body)
            return self._send(200, status(1, "OK", u.path))
        if u.path == "/ISAPI/System/Network/mailing":
            mailer.save(mailer.parse(body))
            return self._send(200, status(1, "OK", u.path))
        if u.path == "/ISAPI/System/Network/mailing/test":
            return self._send(200, status(1, "OK", u.path).replace("</ResponseStatus>", "<errorDescription>%s</errorDescription></ResponseStatus>" % mailer.test(body)))
        if u.path == "/ISAPI/Security/sessionHeartbeat":   # keepalive sesji (Hik-Connect/iVMS)
            return self._send(200, status(1, "OK", u.path))
        if u.path in ("/ISAPI/Security/webCertificate", "/ISAPI/Security/RTSPCertificate"):
            mm = re.search(r"<[Cc]ertificateType>([^<]*)</[Cc]ertificateType>", body)
            if mm and mm.group(1) in ("digest", "digest/basic", "basic"):
                _auth_set("web" if u.path.endswith("webCertificate") else "rtsp", mm.group(1))
            return self._send(200, status(1, "OK", u.path))
        if u.path.startswith("/ISAPI/Event/notification/httpHosts"):
            for k in ("url", "ipAddress", "portNo"):
                mm = re.search(rf"<{k}>([^<]*)</{k}>", body)
                if mm:
                    isapi_common.HTTP_HOST[k] = mm.group(1)
            return self._send(200, status(1, "OK", u.path))
        r = storage.handle("PUT", u.path, body) or storage.tracks_handle("PUT", u.path, body) or storage.snap_handle("PUT", u.path, body)
        if r:
            return self._send(*r)
        if u.path == "/poc/storage":
            try:
                storage.api_put(json.loads(body or "{}"))
            except (ValueError, TypeError, KeyError) as e:
                return self._send(400, json.dumps({"error": str(e)}), "application/json")
            return self._send(200, storage.status_json(), "application/json")
        m = isapi_common.RE_CP.match(u.path)
        if m and m.group(1) and not m.group(2):
            try:
                if not 1 <= int(m.group(1)) <= cams.CUSTOM_N:
                    raise ValueError("id poza zakresem")
                cams.cp_put(int(m.group(1)), body)
            except Exception as e:
                return self._send(400, status(5, f"Bad XML: {e}", u.path))
            return self._send(200, status(1, "OK", u.path))
        m = isapi_common.RE_PROXY.match(u.path)
        if m:
            try:
                c = cams.parse_channel(body)
                cams.add_cam(c["name"], c["ip"], c["port"], c["user"], c["password"], cid=int(m.group(1)), rtsp_main=c["rtsp_main"], rtsp_sub=c["rtsp_sub"], proto=c["proto"])
                threading.Thread(target=camproxy.cap_probe, args=(int(m.group(1)),), daemon=True).start()
            except Exception as e:
                return self._send(400, status(5, f"Bad XML: {e}", u.path))
            return self._send(200, status(1, "OK", u.path))
        m = camproxy.RE_VL.match(u.path)
        if m:
            camproxy.chx_put(m.group(1), "videoLoss", body)
            return self._send(200, status(1, "OK", u.path))
        m = camproxy.RE_CHX.match(u.path)
        if m and m.group(2) != "overlays/capabilities":
            if m.group(2) == "overlays":
                body = camproxy.overlays_norm(m.group(1), body)
            r = camproxy.cam_isapi(m.group(1), "PUT", camproxy.cam_path(None, m), body)
            if r:
                return self._send(r[0], r[1])
            camproxy.chx_put(m.group(1), m.group(2), body)
            return self._send(200, status(1, "OK", u.path))
        m = camproxy.RE_TMP.match(u.path)
        if m:
            r = camproxy.tmp_put(m, body)
            return self._send(r[0], r[1]) if r else self._send(200, status(1, "OK", u.path))
        if not (camproxy.RE_TMP.match(u.path) or camproxy.RE_EVT.match(u.path)):
            r = camproxy.smart_proxy("PUT", u.path, u.query, body)
            if r:
                return self._send(*r)
        m = camproxy.RE_EVT.match(u.path)
        if m and not (m.group(2) or "").endswith("capabilities"):
            cid, cp = camproxy.evt_target(m, u.path)
            sm = re.search(r"<sensitivityLevel>(\d+)</sensitivityLevel>", body or "") if m.group(1) else None
            gm = re.search(r"<gridMap>([0-9a-fA-F]*)</gridMap>", body or "") if m.group(1) else None
            if gm:
                try: cams.grid_set(cid, gm.group(1))
                except Exception as e: print("grid_set:", e, flush=True)
            if sm:
                try: cams.sens_set(cid, int(sm.group(1)))
                except Exception as e: print("sens_set:", e, flush=True)
            r = camproxy.cam_isapi(cid, "PUT", cp, body)
            return self._send(r[0], r[1]) if r else self._send(200, status(1, "OK", u.path))
        m = camproxy.RE_MODE.match(u.path)
        if m:
            r = camproxy.cam_isapi(m.group(1), "PUT", "/ISAPI/Image/channels/1/" + m.group(2), body)
            if r:
                return self._send(r[0], r[1])
            return self._send(200, status(1, "OK", u.path))
        m = camproxy.RE_IMG.match(u.path)
        if m and not m.group(2):
            if self.headers.get("X-UI-Full"):   # nowy UI wysyla caly XML (stary panel tylko Color)
                r = camproxy.cam_isapi(m.group(1), "PUT", "/ISAPI/Image/channels/1", body)
            else:
                r = camproxy.img_put_cam(m.group(1), body)
            if r:
                return self._send(r[0], r[1])
            camproxy.img_save(m.group(1), body)
            return self._send(200, status(1, "OK", u.path))
        if u.path == "/ISAPI/Security/sessionLogout":
            return self._send(200, status(1, "OK", u.path))
        m = camproxy.RE_INTL.match(u.path)
        if m:
            r = camproxy.cam_isapi(m.group(1), "PUT", "/ISAPI/Intelligent/channels/1" + (m.group(2) or ""), body)
            if r:
                return self._send(r[0], r[1])
        m = camproxy.RE_EXC.match(u.path)
        if m:
            camproxy.exc_put(m.group(1), body)
            return self._send(200, status(1, "OK", u.path))
        m = camproxy.RE_TWA.match(u.path)
        if m and not m.group(2):
            r = camproxy.cam_isapi(m.group(1), "PUT", "/ISAPI/System/TwoWayAudio/channels/1", re.sub(r"(<id>)\d+(</id>)", r"\g<1>1\2", body, 1))
            if r:
                return self._send(r[0], r[1])
        m = camproxy.RE_STREAMX.match(u.path)
        if m and not m.group(2):
            r = camproxy.stream_pass("PUT", m, body)
            if r:
                return self._send(r[0], r[1])
        miss("PUT", self.path)
        return self._send(501, status(4, "Not Implemented (PoC)", u.path))

    def _ui(self, p):
        """Nowy interfejs: pliki z ui/ (index.html no-cache, vendor/ dlugo)."""
        base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")
        rel = p[3:].lstrip("/") or "index.html"
        if rel == "config.js":
            config = json.dumps({"native_video_passthrough": browser_native_passthrough_enabled()})
            return self._send(200, "window.CATVISION_CONFIG = %s;" % config, "text/javascript",
                              {"Cache-Control": "no-store"})
        full = os.path.realpath(os.path.join(base, rel))
        if not full.startswith(os.path.realpath(base) + os.sep) or not os.path.isfile(full):
            return self._send(404, "not found", "text/plain")
        ct = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if full.endswith((".js", ".mjs")):
            ct = "text/javascript"
        cc = "public, max-age=31536000, immutable" if rel.startswith("vendor/") else "no-cache"
        return self._send(200, open(full, "rb").read(), ct, {"Cache-Control": cc})

    def _pwa(self, p):
        """PWA domofonu (/app/): pliki z pwa/. Manifest i service worker tylko przez HTTPS - bez TLS aplikacja nie da sie zainstalowac."""
        import ssl as _ssl
        tls_on = isinstance(self.connection, _ssl.SSLSocket)
        if p == "/app":
            return self._send(302, b"", "text/plain", {"Location": "/app/"})
        rel = p[5:] or "index.html"
        if rel == "config.json":
            port = int((conf.load("tls.json", {}) or {}).get("port") or os.environ.get("HTTPS_PORT") or 8444)
            config = {"https": tls_on, "https_port": port,
                      "native_video_passthrough": browser_native_passthrough_enabled()}
            return self._send(200, json.dumps(config), "application/json", {"Cache-Control": "no-store"})
        if rel in ("manifest.webmanifest", "sw.js") and not tls_on:
            return self._send(404, "HTTPS required", "text/plain")
        base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pwa")
        full = os.path.realpath(os.path.join(base, rel))
        if not full.startswith(os.path.realpath(base) + os.sep) or not os.path.isfile(full):
            return self._send(404, "not found", "text/plain")
        ct = "application/manifest+json" if rel.endswith(".webmanifest") else (mimetypes.guess_type(full)[0] or "application/octet-stream")
        if full.endswith((".js", ".mjs")):
            ct = "text/javascript"
        return self._send(200, open(full, "rb").read(), ct, {"Cache-Control": "no-cache"})

    def _static(self, p):
        # stary panel Hikvision usuniety (#20) – UI tylko pod /ui/
        self.send_response(302); self.send_header("Location", "/ui/"); self.send_header("Content-Length", "0"); self.end_headers()

    def log_message(self, fmt, *a):
        print("%s %s" % (self.address_string(), fmt % a))
        try:    # rejestr klientow ISAPI/SDK do pakietu diagnostycznego (diag.py)
            if len(a) >= 2 and isinstance(a[0], str):
                import diag
                rl = a[0].split(" ")
                if len(rl) >= 2:
                    diag.note_request(self.client_address[0], self.headers.get("User-Agent"), rl[0], rl[1], a[1])
        except Exception:
            pass
