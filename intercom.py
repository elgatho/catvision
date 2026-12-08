"""Domofon Hikvision (DS-KV*): status, drzwi, polaczenia, historia zdarzen (ISAPI VideoIntercom/AccessControl), wykrywanie dzwonka."""
import json, os, re, time, threading
import cams, camproxy

_SEEN = set()   # cid ktore kiedykolwiek odpowiedzialy jako domofon
_IS = {}   # cid -> (ts, bool)
_LAST = {}  # cid -> ostatni status polaczenia
# potwierdzone probami na zywo 2026-11-26 (furtka.md par. 17); reszta kodow = "other" z surowym major/minor
_ACS_NAMES = {(1, 4168): "ring", (1, 4169): "ring_timeout", (5, 214): "unlock", (5, 25): "door_open", (5, 26): "door_close"}
_EVENT_TYPES = ["ring", "ring_timeout", "unlock", "door_open", "door_close", "other"]
_SERIALS = {}   # cid -> kolejka ostatnich serialNo (dedupe alertStream + httpHosts)
_DOOR = {}      # cid -> ostatni opublikowany stan kontaktronu
# drzwi/przekaznik z zamkiem furtki: 2 = COM2 (zamek przepiety z COM1, bo przycisk wyjscia AI4 steruje drzwiami 2); 1 = stare okablowanie
LOCK_DOOR = int(os.environ.get("INTERCOM_LOCK_DOOR", "2"))


def was0(cid):
    return cid in _SEEN


def is_intercom(cid):
    """Urzadzenie obsluguje VideoIntercom/callStatus (cache 10 min po sukcesie, 20 s po porazce - domofon bywa chwilowo niedostepny)."""
    c = _IS.get(cid)
    if c and time.time() - c[0] < (600 if c[1] else (20 if was0(cid) else 300)):
        return c[1]
    was = bool(c and c[1]) or cid in _SEEN
    c0 = cams.get_cam(int(cid))
    ok = False
    if c0 and c0.get("ip") and c0.get("password") and not cams.auth_blocked(cid):
        code, js = _j(cid, "GET", "/ISAPI/VideoIntercom/callStatus?format=json")
        ok = code == 200 and isinstance(js, dict) and "CallStatus" in js
        if not ok and was:   # domofon chwilowo zwraca 403/404 - nie tracimy go z listy
            ok = True
    if ok:
        _SEEN.add(cid)
        try: cams.intercom_mark(int(cid))
        except Exception: pass
    _IS[cid] = (time.time(), ok)
    return ok


def list_intercoms():
    return [c["id"] for c in cams.list_cams() if c.get("enabled", True) and c.get("ip") and is_intercom(c["id"])]


_LK = threading.Lock()


def _j(cid, method, path, body=None):
    with _LK:   # domofon jest slaby: rownolegle zadania daja falszywe 403/404 -> serializacja + 1 powtorka
        r = camproxy.cam_isapi(cid, method, path, json.dumps(body) if body is not None else None)
        if r and method == "GET" and r[0] in (403, 404):
            time.sleep(0.4)
            r = camproxy.cam_isapi(cid, method, path, None) or r
    if not r:
        return None, None
    try:
        return r[0], json.loads(r[1]) if r[1].strip() else {}
    except ValueError:
        return r[0], {"raw": r[1][:300]}


_SC = {}   # cid -> (ts, status) - UI odpytuje czesto, domofon jest slaby (zajety przy dzwonieniu z Hik-Connect)


def status(cid):
    c = _SC.get(cid)
    if c and time.time() - c[0] < 30:
        return dict(c[1], call=_LAST.get(cid, c[1].get("call")))
    out = _status(cid)
    if out.get("device") or out.get("doors"):
        _SC[cid] = (time.time(), out)
    return out


def _status(cid):
    out = {"id": int(cid)}
    _, cs = _j(cid, "GET", "/ISAPI/VideoIntercom/callStatus?format=json")
    out["call"] = ((cs or {}).get("CallStatus") or {}).get("status", "unknown")
    _, w = _j(cid, "GET", "/ISAPI/AccessControl/AcsWorkStatus?format=json")
    w = (w or {}).get("AcsWorkStatus") or w or {}
    ds = w.get("doorStatus") or []
    names = {1: "open", 2: "closed", 3: "alwaysOpen", 4: "unknown", 0: "unknown"}   # 4 = brak czujnika/nieznany
    out["doors"] = [{"no": i + 1, "code": v, "state": names.get(v, str(v))} for i, v in enumerate(ds)]
    for k in ("netStatus", "sipStatus", "ezvizStatus", "voipStatus", "wifiStatus", "TFCardStatus"):
        if k in w:
            out[k] = w[k]
    r = camproxy.cam_isapi(cid, "GET", "/ISAPI/System/deviceInfo")
    if r and r[0] == 200:
        g = lambda t: (re.search(r"<%s>([^<]*)</%s>" % (t, t), r[1]) or [None, ""])[1]
        out["device"] = {"model": g("model"), "firmware": g("firmwareVersion"), "serial": g("serialNumber"), "name": g("deviceName")}
    return out


def door(cid, no, cmd):
    """cmd: open|close|alwaysOpen|resume."""
    if cmd not in ("open", "close", "alwaysOpen", "resume") or not (1 <= int(no) <= 2):
        raise ValueError("bad door/cmd")
    r = camproxy.cam_isapi(cid, "PUT", f"/ISAPI/AccessControl/RemoteControl/door/{int(no)}",
                           f'<RemoteControlDoor version="2.0" xmlns="http://www.isapi.org/ver20/XMLSchema"><cmd>{cmd}</cmd></RemoteControlDoor>')
    print("intercom door", cid, no, cmd, r and r[0], flush=True)
    return {"ok": bool(r and r[0] == 200), "code": r[0] if r else None, "resp": (r[1][:300] if r else "unreachable")}


def call(cid, cmd):
    """cmd: answer|reject|hangUp|request|cancel|bellTimeout|deviceOnCall (CallSignal)."""
    if cmd not in ("answer", "reject", "hangUp", "request", "cancel", "bellTimeout", "deviceOnCall"):
        raise ValueError("bad cmd")
    code, j = _j(cid, "PUT", "/ISAPI/VideoIntercom/callSignal?format=json", {"CallSignal": {"cmdType": cmd}})
    return {"ok": code == 200, "code": code, "resp": j}


def history(cid, n=30):
    code, j = _j(cid, "POST", "/ISAPI/AccessControl/AcsEvent?format=json",
                 {"AcsEventCond": {"searchID": "p%d" % int(time.time()), "searchResultPosition": 0, "maxResults": max(1, min(100, int(n))), "major": 0, "minor": 0}})
    items = ((j or {}).get("AcsEvent") or {}).get("InfoList") or []
    out = [{"time": i.get("time"), "major": i.get("major"), "minor": i.get("minor"), "door": i.get("doorNo"), "host": i.get("remoteHostAddr", "")} for i in items]
    out.sort(key=lambda x: x["time"] or "", reverse=True)
    return {"total": ((j or {}).get("AcsEvent") or {}).get("totalMatches"), "items": out}


_IC = {}


def info(cid):
    """Parametry do UI: glosnosc, czas otwarcia drzwi (cache 5 min)."""
    c = _IC.get(cid)
    if c and time.time() - c[0] < 300:
        return dict(c[1])
    out = _info(cid)
    if out:
        _IC[cid] = (time.time(), out)
    return out


def _info(cid):
    out = {}
    r = camproxy.cam_isapi(cid, "GET", f"/ISAPI/AccessControl/Door/param/{LOCK_DOOR}")
    if r and r[0] == 200:
        out["openDuration"] = (re.search(r"<openDuration>(\d+)<", r[1]) or [None, ""])[1]
    names = {}
    for n in (1, 2):
        r = camproxy.cam_isapi(cid, "GET", f"/ISAPI/AccessControl/Door/param/{n}")
        m = r and r[0] == 200 and re.search(r"<doorName>([^<]*)<", r[1])
        if m and m.group(1).strip():
            names[str(n)] = m.group(1).strip()
    if names:
        out["doorNames"] = names
    r = camproxy.cam_isapi(cid, "GET", "/ISAPI/System/IO/inputs")
    if r and r[0] == 200:
        use = {"doorStatus": "Door status", "openDoor": "Exit button"}
        ins = []
        for b in re.findall(r"<IOInputPort[ >].*?</IOInputPort>", r[1], re.S):
            i = re.search(r"<id[^>]*>(\d+)<", b); u = re.search(r"<IOUseType>([^<]*)<", b)
            if i and u and u.group(1) != "disable":
                ins.append({"id": int(i.group(1)), "use": use.get(u.group(1), u.group(1))})
        out["inputs"] = ins
    return out


_RAW_DIR = "/data/intercom_raw"
_RAW_MAX = 2 * 1024 * 1024
_RAWL = threading.Lock()


def raw_log(cid, kind, data):
    """Surowy zapis zdarzenia domofonu (alertStream/hook) do /data/intercom_raw/<kind>_<cid>.log (rotacja 2 MB -> .1). Do rozpoznania kodow, nie do produkcji."""
    import os
    try:
        if isinstance(data, bytes):
            data = data.decode("utf-8", "replace")
        with _RAWL:
            os.makedirs(_RAW_DIR, exist_ok=True)
            f = f"{_RAW_DIR}/{kind}_{int(cid)}.log"
            if os.path.exists(f) and os.path.getsize(f) > _RAW_MAX:
                os.replace(f, f + ".1")
            with open(f, "a", encoding="utf-8") as fh:
                fh.write(time.strftime("%Y-%m-%dT%H:%M:%S ") + data.replace("\r", "").replace("\n", " ") + "\n")
    except Exception as e:
        print("intercom raw_log", e, flush=True)


def on_hook(cid, headers, body):
    """POST z httpHosts domofonu (EventNotificationAlert XML/JSON, czasem multipart z JPEG). Tylko zapis surowy (F1)."""
    ct = headers.get("Content-Type", "")
    txt = body if b"\xff\xd8" not in body else re.sub(rb"\xff\xd8.*?\xff\xd9", b"<jpeg>", body, flags=re.S)
    raw_log(cid, "hook", f"CT={ct} LEN={len(body)} " + txt[:6000].decode("utf-8", "replace"))
    print("intercom hook", cid, ct[:40], len(body), flush=True)


def on_acs(cid, major, minor, door_no=None, raw=None):
    """Zdarzenie AccessControllerEvent (alertStream/httpHosts): dedupe po serialNo, event MQTT, dzwonek od razu, odswiezenie kontaktronu."""
    import events, mqttha
    cid = int(cid)
    a = ((raw or {}).get("AccessControllerEvent") or {}) if isinstance(raw, dict) else {}
    sn = a.get("serialNo")
    if sn is not None:
        q = _SERIALS.setdefault(cid, [])
        if sn in q:
            return
        q.append(sn); del q[:-200]
    name = _ACS_NAMES.get((major, minor), "other")
    print("intercom acs", cid, major, minor, name, flush=True)
    events.cam_ev_record(cid, "intercom", "active")
    ev = {"event_type": name, "major": major, "minor": minor, "serial": sn, "time": (raw or {}).get("dateTime") if isinstance(raw, dict) else None}
    if a.get("unlockType"):
        ev["method"] = a["unlockType"]
    mqttha.publish(f"{mqttha.PREFIX}/{cid}/event", json.dumps(ev))
    if name == "ring" and _LAST.get(cid) != "ring":
        _LAST[cid] = "ring"
        mqttha.publish(f"{mqttha.PREFIX}/{cid}/call", "OFF")
        _ring(cid, "active")
    elif name == "ring_timeout" and _LAST.get(cid) == "ring":
        _LAST[cid] = "idle"
        _ring(cid, "inactive")
    if name in ("door_open", "door_close"):   # kontaktron (AI1): AcsWorkStatus.doorStatus stale = 4, wiec stan tylko ze zdarzen 5/25 (otwarte) i 5/26 (zamkniete)
        v = "ON" if name == "door_open" else "OFF"
        if v != _DOOR.get(cid):
            _DOOR[cid] = v
            mqttha.publish(f"{mqttha.PREFIX}/{cid}/door1", v, True)
        return
    if major == 5 or name == "unlock":   # zmiana stanu drzwi -> odczyt AcsWorkStatus (bez zgadywania, ktory minor = otwarcie)
        threading.Timer(1.0, door_state, args=(cid,)).start()


def door_state(cid):
    """Stan kontaktronu drzwi 1 z AcsWorkStatus (doorStatus: 1 otwarte, 2 zamkniete) -> catvision/<cid>/door1 (retain)."""
    import mqttha
    try:
        _, w = _j(cid, "GET", "/ISAPI/AccessControl/AcsWorkStatus?format=json")
        w = (w or {}).get("AcsWorkStatus") or w or {}
        ds = w.get("doorStatus") or []
        if not ds:
            return None
        v = "ON" if ds[0] == 1 else ("OFF" if ds[0] in (2, 3) else None)
        if v and v != _DOOR.get(cid):
            _DOOR[cid] = v
            mqttha.publish(f"{mqttha.PREFIX}/{cid}/door1", v, True)
        return ds[0]
    except Exception as e:
        print("intercom door_state", e, flush=True)


def _ring(cid, state):
    import events, mqttha
    events.cam_ev_record(int(cid), "doorbell", state)
    mqttha.publish(f"{mqttha.PREFIX}/{cid}/doorbell", "ON" if state == "active" else "OFF")
    if state == "active":
        print("intercom DZWONEK", cid, flush=True)
        events.push_alert(int(cid), "doorbell")
        try:
            import pwa; pwa.notify_ring(int(cid), (cams.get_cam(int(cid)) or {}).get("name", ""))
        except Exception as e:
            print("pwa notify", e, flush=True)
    else:
        try:
            import pwa; pwa.ring_end(int(cid))
        except Exception as e:
            print("pwa ring_end", e, flush=True)


def announce():
    import mqttha
    try:
        import ptz; ptz.announce()
    except Exception as e:
        print("ptz announce", e, flush=True)
    for cid in list_intercoms():
        c = cams.get_cam(cid)
        dev = {"identifiers": [f"catvision_cam{cid}"], "name": f"CatVision {c['name']}", "manufacturer": "Hikvision"}
        mqttha._cfg("binary_sensor", f"{cid}_doorbell", "Dzwonek", {"payload_on": "ON", "payload_off": "OFF", "off_delay": 30}, dev, f"{mqttha.PREFIX}/{cid}/doorbell")
        mqttha._cfg("binary_sensor", f"{cid}_call", "Rozmowa", {"payload_on": "ON", "payload_off": "OFF"}, dev, f"{mqttha.PREFIX}/{cid}/call")
        dn = (info(cid) or {}).get("doorNames", {})
        mqttha.publish(f"homeassistant/event/catvision_{cid}_event/config", json.dumps({
            "name": "Zdarzenia", "unique_id": f"catvision_{cid}_event", "state_topic": f"{mqttha.PREFIX}/{cid}/event", "event_types": _EVENT_TYPES,
            "device_class": "doorbell", "device": dev, "availability_topic": f"{mqttha.PREFIX}/status"}), True)
        mqttha._cfg("binary_sensor", f"{cid}_door1", "Furtka (kontaktron)", {"payload_on": "ON", "payload_off": "OFF", "device_class": "door"}, dev, f"{mqttha.PREFIX}/{cid}/door1")
        mqttha._cfg("sensor", f"{cid}_last_cmd", "Ostatnie polecenie", {"json_attributes_topic": f"{mqttha.PREFIX}/{cid}/last_cmd_attr", "icon": "mdi:console"}, dev, f"{mqttha.PREFIX}/{cid}/last_cmd")
        try:
            import intercom_cfg; intercom_cfg.announce(cid, dev)
        except Exception as e:
            print("intercom_cfg announce", e, flush=True)
        mqttha.publish(f"homeassistant/button/catvision_{cid}_door2_open/config", "", True)   # drzwi 2 nieuzywane (przekaznik 2 wolny)
        for act, nm, ic in (("door1_open", "Otworz " + dn.get(str(LOCK_DOOR), f"drzwi {LOCK_DOOR}"), "mdi:door-open"),
                            ("answer", "Odbierz", "mdi:phone"), ("courier", "Kurier", "mdi:package-variant"), ("reject", "Odrzuc", "mdi:phone-cancel"), ("hangup", "Zakoncz rozmowe", "mdi:phone-hangup")):
            mqttha.publish(f"homeassistant/button/catvision_{cid}_{act}/config", json.dumps({
                "name": nm, "unique_id": f"catvision_{cid}_{act}", "command_topic": f"{mqttha.PREFIX}/{cid}/cmd/{act}", "payload_press": "PRESS",
                "icon": ic, "device": dev, "availability_topic": f"{mqttha.PREFIX}/status"}), True)


def act(cid, what):
    """PWA: furtka | kurier | answer | hangup -> {ok, ...}; wynik jak z przyciskow MQTT (last_cmd)."""
    import mqttha
    cid = int(cid)
    if what in ("furtka", "kurier", "answer"):
        try:
            import pwa; pwa.ring_end(cid)
        except Exception:
            pass
        try:
            import sip; sip.reject_all()
        except Exception:
            pass
    if what == "furtka":
        r = door(cid, LOCK_DOOR, "open")
        ds = door_state(cid) if r["ok"] else None
        mqttha.publish(f"{mqttha.PREFIX}/{cid}/last_cmd", "ok" if r["ok"] else f"blad: {r['code']}")
        mqttha.publish(f"{mqttha.PREFIX}/{cid}/last_cmd_attr", json.dumps({"action": "door1_open", "source": "pwa", "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "code": r["code"], "door_status": ds}))
        return {"ok": r["ok"], "code": r["code"]}
    if what == "kurier":
        return courier_async(cid)
    if what == "answer":
        if _LAST.get(cid) == "ring" or (status(cid) or {}).get("call") == "ring":
            return call(cid, "answer")
        return {"ok": True, "skipped": "no ring"}
    if what == "hangup":
        return call(cid, "hangUp")
    raise ValueError("bad act")


def on_cmd(topic, payload):
    """Polecenie z HA (MQTT button): catvision/<cid>/cmd/<akcja>."""
    import mqttha
    try:
        if topic == "homeassistant/status":   # HA wstal -> ponowne discovery
            if payload.strip() == "online":
                time.sleep(5); announce()
            return
        _, cid, _, act = topic.split("/")[-4:]
        import ptz
        if ptz.command(cid, act, payload):
            return
        if int(cid) not in list_intercoms():
            return
        import intercom_cfg
        done, res = intercom_cfg.command(int(cid), act, payload)
        if done:
            if res:
                mqttha.publish(f"{mqttha.PREFIX}/{cid}/last_cmd", res)
                mqttha.publish(f"{mqttha.PREFIX}/{cid}/last_cmd_attr", json.dumps({"action": act, "value": payload.strip()[:40], "time": time.strftime("%Y-%m-%dT%H:%M:%S")}))
            return
        if payload.strip().upper() != "PRESS":
            return
        if act == "door1_open":
            r = door(int(cid), LOCK_DOOR, "open")
            ds = door_state(int(cid)) if r["ok"] else None
            mqttha.publish(f"{mqttha.PREFIX}/{cid}/last_cmd", "ok" if r["ok"] else f"blad: {r['code']}")
            mqttha.publish(f"{mqttha.PREFIX}/{cid}/last_cmd_attr", json.dumps({"action": act, "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "code": r["code"], "door_status": ds}))
        elif act in ("answer", "reject"):
            call(int(cid), act)
        elif act == "hangup":
            call(int(cid), "hangUp")
        elif act == "courier":
            courier_async(int(cid))
        print("intercom mqtt cmd", cid, act, flush=True)
    except Exception as e:
        print("intercom on_cmd", topic, e, flush=True)


def poller():
    """Co 4 s callStatus kazdego domofonu; zmiana na ring -> dzwonek."""
    import mqttha
    time.sleep(20); n = 0
    while True:
        try:
            for cid in list_intercoms():
                _, cs = _j(cid, "GET", "/ISAPI/VideoIntercom/callStatus?format=json")
                st = ((cs or {}).get("CallStatus") or {}).get("status")
                if not st:
                    continue
                prev = _LAST.get(cid)
                if st != prev:
                    _LAST[cid] = st
                    print("intercom call", cid, prev, "->", st, flush=True)
                    mqttha.publish(f"{mqttha.PREFIX}/{cid}/call", "ON" if st == "onCall" else "OFF")
                    if st == "ring":
                        _ring(cid, "active")
                    elif prev == "ring":
                        _ring(cid, "inactive")
            n += 1
            if n % 30 == 1:
                announce()
            if n % 15 == 1:
                for cid in list_intercoms():
                    door_state(cid)
            if n % 150 == 1:   # co ok. 10 min odczyt konfiguracji z urzadzenia
                import intercom_cfg
                for cid in list_intercoms():
                    intercom_cfg.read(cid)
        except Exception as e:
            print("intercom poller", e, flush=True)
        time.sleep(4)


def start():
    threading.Thread(target=poller, daemon=True).start()
    try:
        import sip; sip.start()
    except Exception as e:
        print('sip start', e, flush=True)


# ---- audio dwukierunkowe: przeglądarka -> domofon (G.711 u-law 8 kHz, TwoWayAudio ch1) ----
import socket, hashlib, os, queue, base64
_TALK = {}   # cid -> dict(q, t, last, stop)
_TLK = threading.Lock()


def _digest(ch, user, pw, method, uri):
    realm = re.search(r'realm="([^"]*)"', ch).group(1); nonce = re.search(r'nonce="([^"]*)"', ch).group(1)
    qop = "auth" if "qop" in ch else None
    cn = os.urandom(8).hex(); md5 = lambda s: hashlib.md5(s.encode()).hexdigest()
    ha1, ha2 = md5(f"{user}:{realm}:{pw}"), md5(f"{method}:{uri}")
    r = md5(f"{ha1}:{nonce}:00000001:{cn}:auth:{ha2}") if qop else md5(f"{ha1}:{nonce}:{ha2}")
    a = f'Digest username="{user}", realm="{realm}", nonce="{nonce}", uri="{uri}", response="{r}"'
    return a + (f', qop=auth, nc=00000001, cnonce="{cn}"' if qop else "")


def _hdr(s):
    d = b""
    while b"\r\n\r\n" not in d:
        x = s.recv(4096)
        if not x:
            break
        d += x
    return d.decode(errors="replace")


def _talk_run(cid, st):
    c = cams.get_cam(int(cid)); ip, user, pw = c["ip"], c.get("user") or "", c.get("password") or ""
    uri = "/ISAPI/System/TwoWayAudio/channels/1/audioData"
    s = None
    try:
        with _LK:   # otwarcie sesji i autoryzacja audioData serializowane z reszta zapytan do domofonu
            camproxy.cam_isapi(cid, "PUT", "/ISAPI/System/TwoWayAudio/channels/1/open", None)
            p = socket.create_connection((ip, 80), 5)
            p.sendall(f"PUT {uri} HTTP/1.1\r\nHost: {ip}\r\nContent-Length: 0\r\n\r\n".encode())
            ch = re.search(r"WWW-Authenticate: (.*)", _hdr(p)).group(1); p.close()
            s = socket.create_connection((ip, 80), 5)
            s.sendall(f"PUT {uri} HTTP/1.1\r\nHost: {ip}\r\nAuthorization: {_digest(ch, user, pw, 'PUT', uri)}\r\n"
                      f"Content-Type: application/octet-stream\r\nContent-Length: 100000000\r\n\r\n".encode())
        st["ok"] = True
        while not st["stop"].is_set():
            try:
                b = st["q"].get(timeout=0.5)
            except queue.Empty:
                if time.time() - st["last"] > 6:   # przegladarka przestala wysylac
                    break
                b = b"\xff" * 400   # cisza utrzymuje strumien
            s.sendall(b)
    except Exception as e:
        st["err"] = str(e); print("intercom talk", cid, e, flush=True)
    finally:
        try:
            s and s.close()
        except OSError:
            pass
        with _LK:
            camproxy.cam_isapi(cid, "PUT", "/ISAPI/System/TwoWayAudio/channels/1/close", None)
        with _TLK:
            if _TALK.get(cid) is st:
                _TALK.pop(cid, None)


def talk(cid, op, data=None):
    """op: start | data (base64 u-law) | stop. Zwraca dict(ok=...)."""
    cid = int(cid)
    with _TLK:
        st = _TALK.get(cid)
        if op == "start":
            if st:
                return {"ok": True, "already": True}
            st = {"q": queue.Queue(maxsize=100), "last": time.time(), "stop": threading.Event(), "ok": False}
            st["t"] = threading.Thread(target=_talk_run, args=(cid, st), daemon=True); st["t"].start()
            _TALK[cid] = st
            return {"ok": True}
        if op == "stop":
            if st:
                st["stop"].set()
            return {"ok": True}
        if op == "data":
            if not st:
                return {"ok": False, "error": "no session"}
            st["last"] = time.time()
            try:
                st["q"].put_nowait(base64.b64decode(data or ""))
            except queue.Full:
                pass
            return {"ok": True}
    return {"ok": False, "error": "bad op"}


# ---- odpowiedz dla kuriera: komunikat (Piper TTS -> u-law 8 kHz) + otwarcie drzwi 1 ----
COURIER_FILE = "/data/courier.ulaw"
_CBUSY = threading.Lock()


def courier(cid, open_door=True):
    cid = int(cid)
    if not os.path.exists(COURIER_FILE):
        return {"ok": False, "error": "brak " + COURIER_FILE}
    if not _CBUSY.acquire(blocking=False):
        return {"ok": False, "error": "w toku"}
    try:
        try:
            if (status(cid) or {}).get("call") == "ring":
                call(cid, "answer"); time.sleep(0.5)
        except Exception as e:
            print("intercom courier answer", e, flush=True)
        data = open(COURIER_FILE, "rb").read()
        talk(cid, "start")
        for _ in range(30):
            st = _TALK.get(cid)
            if st and st.get("ok"):
                break
            time.sleep(0.2)
        else:
            return {"ok": False, "error": "talk nie wystartowal"}
        t0 = time.time()
        for i in range(0, len(data), 160):   # 20 ms ramki, tempo czasu rzeczywistego
            talk(cid, "data", base64.b64encode(data[i:i + 160]).decode())
            time.sleep(max(0, t0 + (i + 160) / 8000.0 - time.time()))
        time.sleep(0.5)
        talk(cid, "stop")
        res = {"ok": True, "played": len(data) / 8000.0}
        if open_door:
            res["door"] = door(cid, LOCK_DOOR, "open")
        print("intercom courier", cid, res, flush=True)
        return res
    finally:
        _CBUSY.release()


def courier_async(cid, open_door=True):
    threading.Thread(target=courier, args=(cid, open_door), daemon=True).start()
    return {"ok": True, "started": True}
