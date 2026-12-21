"""GET /poc/* (panel, konfiguracja, logi, zdarzenia) - mixin klasy http_core.H."""
import json, threading, time, sys, os, secrets, re, hashlib, subprocess
from urllib.parse import urlparse, parse_qs
from xml.sax.saxutils import escape

import db as _dbm
import conf
import mailer, mqttha, auth
import cams, playback, storage
import camproxy
import isapi_common
import uiauth
import poc_api
from isapi_dynamic import status, miss, dynamic, REAL, REAL404, UNSUPPORTED, _auth_xml, _auth_set
from http_base import NOT_HANDLED


class PocGetMixin:

    def _get_poc_early(self):
        """Galezie GET oparte o self.path (przed normalizacja sciezki)."""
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
        return NOT_HANDLED

    def _get_poc(self, u):
        """Galezie GET /poc/* po normalizacji sciezki."""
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
        if u.path == "/poc/sadp/commands":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import sadp
            return self._send(200, json.dumps({"commands": sadp.list_commands()}), "application/json")
        if u.path == "/poc/sadp/scan":
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import sadp
            q = parse_qs(u.query)
            try:
                to = float(q.get("timeout", ["5"])[0])
            except (ValueError, TypeError):
                to = 5.0
            try:
                devs = sadp.discover(timeout=to)
                existing = {str(c.get("ip") or ""): c.get("id") for c in cams.list_cams()}
                for d in devs:
                    cid = existing.get(d.get("ip") or "")
                    d["added"] = cid is not None
                    d["cam_id"] = cid
                return self._send(200, json.dumps({"devices": devs, "commands": sadp.list_commands()}), "application/json")
            except Exception as ex:
                return self._send(500, json.dumps({"error": "%s: %s" % (type(ex).__name__, ex)}), "application/json")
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
        return NOT_HANDLED
