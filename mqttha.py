"""Minimalny klient MQTT (bez zaleznosci) + MQTT Discovery: binary_sensory HA dla zdarzen, ktorych hikvision_next nie obsluguje
(PIR, faceSnap, facedetection, scenechangedetection, storageDetection, badvideo, videomismatch). Konfiguracja: panel (System > MQTT) -> /data/mqtt.json; env MQTT_HOST/PORT/USER/PASSWORD tylko jednorazowo zasiewaja plik przy pierwszym starcie."""
import os, socket, threading, time, json, queue

import conf
_C = {"host": "", "port": 1883, "user": "", "password": ""}
_GEN = [0]       # zmiana konfiguracji -> petla zrywa polaczenie i laczy sie na nowo
_OK = {"ok": False, "err": ""}


def reload():
    """Czyta /data/mqtt.json; brak pliku + env MQTT_HOST = zasiew z env (migracja)."""
    d = conf.load("mqtt.json", None)
    if not d and os.environ.get("MQTT_HOST"):
        d = {"host": os.environ["MQTT_HOST"], "port": int(os.environ.get("MQTT_PORT", "1883")),
             "user": os.environ.get("MQTT_USER", ""), "password": os.environ.get("MQTT_PASSWORD", "")}
        conf.save("mqtt.json", d)
    d = d or {}
    _C.update(host=str(d.get("host", "")).strip(), port=int(d.get("port") or 1883), user=str(d.get("user", "")), password=str(d.get("password", "")))
    _GEN[0] += 1


def get_config():
    """Dla panelu: bez hasla (tylko znacznik, czy ustawione)."""
    return {"host": _C["host"], "port": _C["port"], "user": _C["user"], "password_set": bool(_C["password"]),
            "connected": _OK["ok"] and bool(_C["host"]), "error": _OK["err"]}


def set_config(j):
    host = str(j.get("host", "")).strip()
    port = int(j.get("port") or 1883)
    if not 1 <= port <= 65535: raise ValueError("bad port")
    d = {"host": host, "port": port, "user": str(j.get("user", "")),
         "password": str(j["password"]) if j.get("password") else _C["password"]}   # puste haslo = bez zmiany
    if j.get("clear_password"): d["password"] = ""
    conf.save("mqtt.json", d)
    reload()


def test(j=None):
    """Probne polaczenie z podanymi (lub zapisanymi) danymi; zwraca None albo tekst bledu."""
    j = j or {}
    host = str(j.get("host") or _C["host"]).strip(); port = int(j.get("port") or _C["port"])
    user = str(j.get("user", _C["user"])); pw = str(j["password"]) if j.get("password") else _C["password"]
    if not host: return "no host"
    try:
        s = _connect(host, port, user, pw, probe=True); s.close()
    except Exception as e:
        return str(e)
    return None


PREFIX = "catvision"
EXTRA = {"PIR": "PIR", "faceSnap": "Zrzut twarzy", "facedetection": "Wykrycie twarzy", "scenechangedetection": "Zmiana sceny",
         "storageDetection": "Błąd dysku kamery", "badvideo": "Zły obraz", "videomismatch": "Niezgodność wideo"}
_Q = queue.Queue()


def _s(b):
    return len(b).to_bytes(2, "big") + b


def _rl(n):
    o = b""
    while True:
        d, n = n % 128, n // 128
        o += bytes([d | (128 if n else 0)])
        if not n:
            return o


def _pub(topic, payload, retain=False):
    t = topic.encode(); p = payload.encode() if isinstance(payload, str) else payload
    body = _s(t) + p
    return bytes([0x31 if retain else 0x30]) + _rl(len(body)) + body


import re as _re
_DISC = _re.compile(r"^homeassistant/[a-z_]+/catvision_(?:cam)?(\d+)_")
_TOPFILE = os.environ.get("MQTT_TOPICS_FILE", "/data/mqtt_topics.json")
_TOPICS = {}   # cid -> set(topiki discovery z niepusta konfiguracja) - do usuniecia encji wylaczonej kamery
_TLOCK = threading.Lock()
_PURGING = set()
try:
    _TOPICS = {int(k): set(v) for k, v in json.load(open(_TOPFILE)).items()}
except (OSError, ValueError):
    pass
# migracja nvrpoc -> catvision: stare retained discovery (nvrpoc_*) czyscimy raz po polaczeniu z brokerem
_LEGACY = sorted(t for v in _TOPICS.values() for t in v if "/nvrpoc_" in t)
for _v in _TOPICS.values():
    _v.difference_update(_LEGACY)


def _cam_enabled(cid):
    try:
        import cams
        c = cams.get_cam(cid)
        return bool(c) and bool(c.get("enabled", 1))
    except Exception:
        return True


def _save_topics():
    try:
        tmp = _TOPFILE + ".tmp"
        json.dump({str(k): sorted(v) for k, v in _TOPICS.items()}, open(tmp, "w")); os.replace(tmp, _TOPFILE)
    except OSError:
        pass


def purge(cid):
    """Usuwa z HA wszystkie encje kamery (pusta retained konfiguracja discovery)."""
    with _TLOCK:
        tops = _TOPICS.pop(int(cid), set())
        if tops: _save_topics()
    for t in tops:
        if _C["host"]: _Q.put(_pub(t, "", True))
    return len(tops)


def publish(topic, payload, retain=False):
    m = _DISC.match(topic)
    if m and retain:
        cid = int(m.group(1))
        if payload and cid in _PURGING:    # tryb czyszczenia: ta sama konfiguracja, ale pusta = usuniecie encji
            payload = ""
        if payload:
            if not _cam_enabled(cid):      # wylaczona kamera = brak encji w HA
                return
            with _TLOCK:
                if topic not in _TOPICS.setdefault(cid, set()):
                    _TOPICS[cid].add(topic); _save_topics()
        else:
            with _TLOCK:
                if topic in _TOPICS.get(cid, ()): _TOPICS[cid].discard(topic); _save_topics()
    if _C["host"]:
        _Q.put(_pub(topic, payload, retain))


def _connect(host=None, port=None, user=None, pw=None, probe=False):
    host = host or _C["host"]; port = port or _C["port"]
    user = _C["user"] if user is None else user; pw = _C["password"] if pw is None else pw
    s = socket.create_connection((host, port), 10)
    s.settimeout(10)
    flags = 0x02 | (0x80 if user else 0) | (0x40 if user and pw else 0) | 0x04 | 0x20
    pl = _s(b"catvision-test" if probe else b"catvision") + _s(f"{PREFIX}/status".encode()) + _s(b"offline")
    if user:
        pl += _s(user.encode()) + (_s(pw.encode()) if pw else b"")
    body = _s(b"MQTT") + bytes([4, flags | 0x04 | 0x20]) + (30).to_bytes(2, "big") + pl
    s.sendall(b"\x10" + _rl(len(body)) + body)
    r = s.recv(4)
    if len(r) < 4 or r[3] != 0:
        s.close()
        raise OSError("MQTT CONNACK %r" % r)
    if probe:
        return s
    s.sendall(_pub(f"{PREFIX}/status", "online", True))
    if _CMD["fn"]:   # subskrypcja polecen z HA (przyciski domofonu): catvision/<cid>/cmd/<akcja>
        b = (1).to_bytes(2, "big") + b"".join(_s(t.encode()) + b"\x00" for t in (f"{PREFIX}/+/cmd/+", "homeassistant/status"))
        s.sendall(b"\x82" + _rl(len(b)) + b)
    return s


_CMD = {"fn": None}


def _reader(s):
    """Odbior przychodzacych PUBLISH (QoS 0) - przekazuje do _CMD['fn'](topic, payload); przy bledzie zamyka gniazdo (-> reconnect)."""
    def rd(n):
        b = b""
        while len(b) < n:
            try:
                c = s.recv(n - len(b))
            except socket.timeout:
                if not b:
                    continue
                raise
            if not c:
                raise OSError("eof")
            b += c
        return b
    try:
        while True:
            h = rd(1)[0]
            n, m = 0, 0
            while True:
                d = rd(1)[0]; n += (d & 127) << m; m += 7
                if not d & 128:
                    break
            body = rd(n) if n else b""
            if h >> 4 == 3 and len(body) > 2:
                tl = int.from_bytes(body[:2], "big"); off = 2 + tl + (2 if (h >> 1) & 3 else 0)
                if _CMD["fn"]:
                    threading.Thread(target=_CMD["fn"], args=(body[2:2 + tl].decode(errors="replace"), body[off:].decode(errors="replace")), daemon=True).start()
    except Exception:
        try: s.close()
        except OSError: pass


def _loop():
    while True:
        if not _C["host"]:
            _OK["ok"] = False; time.sleep(2); continue
        gen = _GEN[0]
        try:
            s = _connect(); s.settimeout(1); last = time.time(); _OK.update(ok=True, err="")
            threading.Thread(target=_reader, args=(s,), daemon=True).start()
            for _t in list(_LEGACY):
                s.sendall(_pub(_t, "", True)); _LEGACY.remove(_t)
            _announce()
            while True:
                try:
                    s.sendall(_Q.get(timeout=5)); last = time.time()
                except queue.Empty:
                    pass
                if time.time() - last > 20:
                    s.sendall(b"\xc0\x00"); last = time.time()
                if gen != _GEN[0]:   # zmieniona konfiguracja w panelu -> polacz od nowa
                    s.close(); break
        except Exception as e:
            _OK.update(ok=False, err=str(e))
            print("mqttha", e, flush=True)
            for _ in range(15):
                if gen != _GEN[0]: break
                time.sleep(1)


_ANN = {"fn": None}


def _announce():
    if _ANN["fn"]:
        try:
            _ANN["fn"]()
        except Exception as e:
            print("mqttha announce", e, flush=True)


def discovery(cid, name, types):
    """Publikuje config binary_sensor dla kazdego wspieranego typu z EXTRA (retain)."""
    dev = {"identifiers": [f"catvision_cam{cid}"], "name": f"CatVision {name}", "manufacturer": "CatVision"}
    for t, label in EXTRA.items():
        topic = f"homeassistant/binary_sensor/catvision_{cid}_{t}/config"
        if t in types:
            publish(topic, json.dumps({"name": label, "unique_id": f"catvision_{cid}_{t}", "state_topic": f"{PREFIX}/{cid}/{t}",
                                       "payload_on": "ON", "payload_off": "OFF", "off_delay": 30, "device": dev,
                                       "availability_topic": f"{PREFIX}/status", "device_class": "motion" if t in ("PIR", "facedetection", "faceSnap") else None}), True)
        else:
            publish(topic, "", True)


def problem_discovery(cid, name):
    dev = {"identifiers": [f"catvision_cam{cid}"], "name": f"CatVision {name}", "manufacturer": "CatVision"}
    publish(f"homeassistant/binary_sensor/catvision_{cid}_problem/config", json.dumps({
        "name": "Auth problem", "unique_id": f"catvision_{cid}_problem", "state_topic": f"{PREFIX}/{cid}/problem",
        "payload_on": "ON", "payload_off": "OFF", "device": dev, "availability_topic": f"{PREFIX}/status",
        "device_class": "problem"}), True)


def image_discovery(cid, name):
    """Encja image 'Ostatnie zdarzenie' (obraz z chwili zdarzenia) + sensor timestamp z typem w atrybucie."""
    dev = {"identifiers": [f"catvision_cam{cid}"], "name": f"CatVision {name}", "manufacturer": "CatVision"}
    publish(f"homeassistant/image/catvision_{cid}_last_event/config", json.dumps({
        "name": "Ostatnie zdarzenie", "unique_id": f"catvision_{cid}_last_event_image", "image_topic": f"{PREFIX}/{cid}/last_image",
        "content_type": "image/jpeg", "device": dev, "availability_topic": f"{PREFIX}/status"}), True)
    publish(f"homeassistant/sensor/catvision_{cid}_last_event/config", json.dumps({
        "name": "Czas ostatniego zdarzenia", "unique_id": f"catvision_{cid}_last_event_time", "state_topic": f"{PREFIX}/{cid}/last_event",
        "json_attributes_topic": f"{PREFIX}/{cid}/last_event_attr", "value_template": "{{ value }}", "device_class": "timestamp",
        "device": dev, "availability_topic": f"{PREFIX}/status"}), True)


def last_event(cid, typ, ts, jpg=None):
    publish(f"{PREFIX}/{cid}/last_event_attr", json.dumps({"type": typ}), True)
    publish(f"{PREFIX}/{cid}/last_event", time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts)), True)
    if jpg:
        publish(f"{PREFIX}/{cid}/last_image", jpg, True)


def _cfg(kind, uid, name, extra, dev, state_topic):
    d = {"name": name, "unique_id": f"catvision_{uid}", "state_topic": state_topic, "device": dev, "availability_topic": f"{PREFIX}/status"}
    d.update(extra)
    publish(f"homeassistant/{kind}/catvision_{uid}/config", json.dumps(d), True)


NVR_DEV = {"identifiers": ["catvision_nvr"], "name": "CatVision", "manufacturer": "CatVision"}


def state_discovery(disks, cams_):
    """Encje urzadzenia 'NVR PoC': CPU/RAM/uptime/wersja/nagrywajace kamery, per dysk (zajetosc, wolne, problem), per kamera (connectivity)."""
    T = f"{PREFIX}/nvr"
    for uid, nm, tpl, extra in (
        ("nvr_cpu", "CPU", "cpu", {"unit_of_measurement": "%", "state_class": "measurement", "icon": "mdi:cpu-64-bit"}),
        ("nvr_ram", "RAM", "ram_mb", {"unit_of_measurement": "MB", "state_class": "measurement", "icon": "mdi:memory"}),
        ("nvr_uptime", "Uptime", "uptime_h", {"unit_of_measurement": "h", "icon": "mdi:timer-outline"}),
        ("nvr_version", "Wersja", "version", {"icon": "mdi:tag"}),
        ("nvr_recording", "Nagrywajace kamery", "recording", {"state_class": "measurement", "icon": "mdi:record-rec"})):
        _cfg("sensor", uid, nm, dict(extra, value_template="{{ value_json.%s }}" % tpl), NVR_DEV, T)
    for d in disks:
        n = d["name"]; t = f"{PREFIX}/disk/{n}"
        _cfg("sensor", f"disk_{n}_used", f"Dysk {n} zajetosc", {"unit_of_measurement": "%", "state_class": "measurement", "value_template": "{{ value_json.used_pct }}", "icon": "mdi:harddisk"}, NVR_DEV, t)
        _cfg("sensor", f"disk_{n}_free", f"Dysk {n} wolne", {"unit_of_measurement": "GB", "device_class": "data_size", "state_class": "measurement", "value_template": "{{ value_json.free_gb }}"}, NVR_DEV, t)
        _cfg("sensor", f"disk_{n}_state", f"Dysk {n} stan", {"value_template": "{{ value_json.state }}", "icon": "mdi:harddisk-plus"}, NVR_DEV, t)
        _cfg("binary_sensor", f"disk_{n}_problem", f"Dysk {n} problem", {"device_class": "problem", "value_template": "{{ 'ON' if value_json.state != 'ok' else 'OFF' }}"}, NVR_DEV, t)
    for c in cams_:
        cid = c["id"]
        _cfg("binary_sensor", f"cam{cid}_conn", "Polaczenie", {"device_class": "connectivity", "payload_on": "ON", "payload_off": "OFF"},
             {"identifiers": [f"catvision_cam{cid}"], "name": f"CatVision {c.get('name') or cid}", "manufacturer": "CatVision"}, f"{PREFIX}/{cid}/connectivity")


def state_publish(nvr, disks, conn):
    publish(f"{PREFIX}/nvr", json.dumps(nvr))
    for n, v in disks.items():
        publish(f"{PREFIX}/disk/{n}", json.dumps(v))
    for cid, on in conn.items():
        publish(f"{PREFIX}/{cid}/connectivity", "ON" if on else "OFF")


def problem(cid, on):
    publish(f"{PREFIX}/{cid}/problem", "ON" if on else "OFF", True)


def event(cid, t, state):
    if t in EXTRA:
        publish(f"{PREFIX}/{cid}/{t}", "ON" if state == "active" else "OFF")


def start(announce_fn, cmd_fn=None):
    reload()
    _ANN["fn"] = announce_fn
    _CMD["fn"] = cmd_fn
    threading.Thread(target=_loop, daemon=True).start()
