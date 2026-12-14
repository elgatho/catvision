#!/usr/bin/env python3
"""PoC: minimalny serwer zgodny z ISAPI (Hikvision NVR), serwujacy oryginalny panel `webs`.

Zaimplementowane (na podstawie webs/doc/script/isapi/webAuth.js i lib/utils.js: encodePwd):
  GET  /ISAPI/Security/sessionLogin/capabilities?username=U
  POST /ISAPI/Security/sessionLogin
  PUT  /ISAPI/Security/sessionLogout
Reszta /ISAPI/* -> 501 w XML (do uzupelniania w miare analizy).

Uruchomienie:  python3 isapi_server.py --webs <katalog webs> [--port 8080] [--user admin --password ...]
"""
import subprocess, json, threading, time, sys, argparse, hashlib, os, secrets, re, mimetypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from xml.sax.saxutils import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db as _dbm
import conf
import mailer, mqttha
import cams, playback, storage
import isapi_common, camproxy, events, poc_api, http_core

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--webs", default=os.environ.get("WEBS_DIR", "."))
    ap.add_argument("--port", type=int, default=int(os.environ.get("HTTP_PORT", "8080")))
    ap.add_argument("--user", default=os.environ.get("NVR_USER", "admin"))
    ap.add_argument("--password", default=os.environ.get("NVR_PASSWORD", ""))
    a = ap.parse_args()
    isapi_common.State.user, isapi_common.State.password = a.user, a.password
    import auth; auth.init(a.user, a.password)
    http_core.H.webs = a.webs
    print(f"ISAPI PoC na :{a.port}, webs={a.webs}")
    import threading
    threading.Thread(target=events.alert_pusher, daemon=True).start()
    threading.Thread(target=events.cam_stream_manager, daemon=True).start()
    import intercom; intercom.start()
    import diag; diag.start()
    import ntpd; ntpd.start()
    threading.Thread(target=events.faces_loop, daemon=True).start()
    threading.Thread(target=events.state_loop, daemon=True).start()
    import rtsp; threading.Thread(target=events.image_loop, args=(rtsp.snapshot,), daemon=True).start()
    threading.Thread(target=events.stall_watch, daemon=True).start()
    threading.Thread(target=poc_api.res_sampler, daemon=True).start()
    threading.Thread(target=events.disk_monitor, daemon=True).start()
    mqttha.start(events.mqtt_announce, lambda t, p: __import__("intercom").on_cmd(t, p)); threading.Thread(target=events.mqtt_refresh, daemon=True).start()
    import rtsp
    threading.Thread(target=mailer.event_loop, args=(rtsp.snapshot, lambda i: (cams.get_cam(i) or {}).get('name') or 'Camera %d' % i), daemon=True).start()
    try:
        import tls, ssl
        ctx = tls.context()

        class TS(ThreadingHTTPServer):
            def get_request(self):
                c, ad = self.socket.accept()
                return tls.wrap(ctx, c), ad

            def handle_error(self, request, client_address):
                pass   # nieudane handshake'e (klient nie ufa certowi) nie sa bledem
        tp = int(os.environ.get("HTTPS_PORT", "8443"))
        s2 = TS(("0.0.0.0", tp), http_core.H)
        threading.Thread(target=s2.serve_forever, daemon=True).start()
        print("HTTPS na :%d" % tp, flush=True)
    except Exception as ex:
        print("HTTPS wylaczone:", ex, flush=True)
    ThreadingHTTPServer(("0.0.0.0", a.port), http_core.H).serve_forever()

