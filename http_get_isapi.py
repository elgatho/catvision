"""GET /ISAPI/* i /SDK/* (statyki, proxy do kamer) - mixin klasy http_core.H."""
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


class IsapiGetMixin:

    def _get_isapi(self, u):
        """GET /ISAPI/*, /SDK/* i pliki statyczne; zawsze odpowiada."""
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
        return NOT_HANDLED
