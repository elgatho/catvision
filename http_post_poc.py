"""POST /poc/* (konfiguracja, domofon, kamery, logowanie) - mixin klasy http_core.H."""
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


class PocPostMixin:

    def _post_poc_a(self, u, n):
        """POST /poc/* obslugiwane przed wczytaniem body (restore, mqtt, server, ntp, tls)."""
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
        return NOT_HANDLED

    def _post_poc_b(self, u, n, body):
        """POST /poc/* z wczytanym body (domofon, push, ptz, kamery, login)."""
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
        if u.path in ("/poc/sadp/scan", "/poc/sadp/cmd", "/poc/sadp/add"):   # Hikvision SADP discovery i komendy sieciowe; haslo tylko w body
            if self._level != auth.ADMIN:
                return self._send(403, json.dumps({"error": "forbidden"}), "application/json")
            import sadp
            try:
                j = json.loads(body or "{}")
                if u.path == "/poc/sadp/scan":
                    to = float(j.get("timeout") or 5.0)
                    devs = sadp.discover(timeout=to)
                    existing = {str(c.get("ip") or ""): c.get("id") for c in cams.list_cams()}
                    for d in devs:
                        cid = existing.get(d.get("ip") or "")
                        d["added"] = cid is not None
                        d["cam_id"] = cid
                    return self._send(200, json.dumps({"devices": devs, "commands": sadp.list_commands()}), "application/json")
                if u.path == "/poc/sadp/add":
                    host = str(j.get("host") or j.get("ip") or "").strip()
                    rport = int(j.get("rtsp_port") or 554)
                    if not re.fullmatch(r"[A-Za-z0-9.\-]{1,100}", host) or not 1 <= rport <= 65535:
                        raise ValueError("bad host/port")
                    user = str(j.get("user") or "admin")
                    pw = str(j.get("pass") or j.get("password") or "")
                    name = str(j.get("name") or host).strip()[:64] or host
                    cid = cams.add_cam(name, host, rport, user, pw, "", "", proto="ISAPI")
                    return self._send(200, json.dumps({"id": cid, "ok": True}), "application/json")
                cmd = str(j.get("cmd") or j.get("command") or "").strip()
                if not cmd:
                    raise ValueError("missing command")
                to = float(j.get("timeout") or 5.0)
                unicast = bool(j.get("unicast"))
                res = sadp.send_command(cmd, j, timeout=to, unicast=unicast)
                return self._send(200 if res.get("ok") else 502, json.dumps(res), "application/json")
            except (ValueError, TypeError) as ex:
                return self._send(400, json.dumps({"error": str(ex)}), "application/json")
            except OSError as ex:
                return self._send(502, json.dumps({"error": str(ex)}), "application/json")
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
        return NOT_HANDLED
