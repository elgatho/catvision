"""PUT /ISAPI/* i /poc/storage (konfiguracja, proxy do kamer) - mixin klasy http_core.H."""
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


class IsapiPutMixin:

    def _put_isapi(self, u, body):
        """PUT: ISAPI, storage, proxy do kamer."""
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
        return NOT_HANDLED
