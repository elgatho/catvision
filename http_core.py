"""Serwer HTTP: klasa H (uwierzytelnianie, statyki panelu, dyspozytor metod).
Galezie routingu sa w mixinach: http_get_poc, http_get_isapi, http_post_poc, http_put_isapi; odpowiedzi ISAPI w isapi_dynamic.
Mixin zwraca http_base.NOT_HANDLED, gdy zadna galaz nie pasuje (wtedy dyspozytor idzie dalej)."""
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

from isapi_dynamic import dynamic, REAL, REAL404, UNSUPPORTED, miss, status  # noqa: F401  (kompatybilnosc: http_core.status itd.)
from isapi_dynamic import _auth_get, _auth_set, _auth_xml, _SEC_NS, MISS_LOG  # noqa: F401
from http_base import NOT_HANDLED
from http_get_poc import PocGetMixin
from http_get_isapi import IsapiGetMixin
from http_post_poc import PocPostMixin
from http_put_isapi import IsapiPutMixin


def browser_native_passthrough_enabled():
    import serversettings
    return serversettings.browser_native_passthrough()


class H(PocGetMixin, IsapiGetMixin, PocPostMixin, IsapiPutMixin, BaseHTTPRequestHandler):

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
        if self._get_poc_early() is not NOT_HANDLED:
            return
        u = urlparse(self.path)
        u = u._replace(path=self._chpath(u.path))
        if u.path == "/":
            return self._send(302, b"", "text/plain", {"Location": "/ui/"})
        if u.path.startswith("/ui/") or u.path == "/ui":
            return self._ui(u.path)
        if u.path.startswith("/app/") or u.path == "/app":
            return self._pwa(u.path)
        if self._get_poc(u) is not NOT_HANDLED:
            return
        return self._get_isapi(u)

    def do_POST(self):
        if not self._auth():
            return
        u = urlparse(self.path)
        u = u._replace(path=self._chpath(u.path))
        n = int(self.headers.get("Content-Length") or 0)
        if self._post_poc_a(u, n) is not NOT_HANDLED:
            return
        body = self.rfile.read(n).decode(errors="replace")
        if self._post_poc_b(u, n, body) is not NOT_HANDLED:
            return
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
        if self._put_isapi(u, body) is not NOT_HANDLED:
            return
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
