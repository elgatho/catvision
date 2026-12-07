"""PTZ kamer ISAPI (obrot/pochyl/zoom, presety): API /poc/ptz, encje HA (przyciski kierunkow, stop, select preset)."""
import json, re, threading, time
import cams, camproxy

_LK = threading.Lock()
_INFO = {}    # cid -> (ts, info|None)
_STOP = {}    # cid -> Timer (watchdog: kamera sama sie zatrzyma)
_SEL = {}     # cid -> ostatnio wybrany preset (stan encji select)
_X = lambda x, t: (re.search(r"<%s>([^<]*)</%s>" % (t, t), x) or [None, None])[1]
_NS = 'xmlns="http://www.isapi.org/ver20/XMLSchema"'
_DIRS = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}   # (pan, tilt)


def _req(cid, method, path, body=None):
    with _LK:
        return camproxy.cam_isapi(cid, method, path, body)


def info(cid):
    """None gdy kamera nie ma PTZ; cache 10 min (po bledzie 1 min)."""
    c = _INFO.get(cid)
    if c and time.time() - c[0] < (600 if c[1] else 60):
        return c[1]
    c0 = cams.get_cam(int(cid)); res = None
    if c0 and c0.get("ip") and c0.get("password") and c0.get("proto") in ("", "ISAPI", None) and not cams.auth_blocked(cid):
        r = _req(cid, "GET", "/ISAPI/PTZCtrl/channels/1")
        if r and r[0] == 200 and (_X(r[1], "panSupport") == "true" or _X(r[1], "tiltSupport") == "true"):
            res = {"pan": _X(r[1], "panSupport") == "true", "tilt": _X(r[1], "tiltSupport") == "true", "zoom": _X(r[1], "zoomSupport") == "true"}
    _INFO[cid] = (time.time(), res)
    return res


def list_ptz():
    return [c["id"] for c in cams.list_cams() if c.get("enabled", True) and c.get("ip") and info(c["id"])]


def presets(cid):
    r = _req(cid, "GET", "/ISAPI/PTZCtrl/channels/1/presets")
    out = []
    if r and r[0] == 200:
        for m in re.finditer(r"<PTZPreset>(.*?)</PTZPreset>", r[1], re.S):
            pid = _X(m.group(1), "id")
            if pid and pid.isdigit():
                out.append({"id": int(pid), "name": _X(m.group(1), "presetName") or "Preset %s" % pid})
    return sorted(out, key=lambda p: p["id"])


def status(cid):
    i = info(cid)
    return {"id": cid, "name": (cams.get_cam(cid) or {}).get("name", ""), "pan": i["pan"], "tilt": i["tilt"], "zoom": i["zoom"], "presets": presets(cid)}


def _cont(cid, pan, tilt, zoom):
    c = lambda v: max(-100, min(100, int(v)))
    r = _req(cid, "PUT", "/ISAPI/PTZCtrl/channels/1/continuous", f"<PTZData {_NS}><pan>{c(pan)}</pan><tilt>{c(tilt)}</tilt><zoom>{c(zoom)}</zoom></PTZData>")
    return {"ok": bool(r and r[0] == 200), "code": r[0] if r else None}


def stop(cid):
    t = _STOP.pop(cid, None)
    if t:
        t.cancel()
    return _cont(cid, 0, 0, 0)


def move(cid, pan, tilt, zoom=0, duration=None):
    """Ruch ciagly; zatrzymanie po `duration` s (HA: impuls) lub po 10 s (watchdog, gdy UI zgubi 'stop')."""
    if not info(cid):
        return {"ok": False, "code": None, "error": "no ptz"}
    old = _STOP.pop(cid, None)
    if old:
        old.cancel()
    r = _cont(cid, pan, tilt, zoom)
    if r["ok"]:
        t = threading.Timer(min(float(duration), 10.0) if duration else 10.0, lambda: (_STOP.pop(cid, None), _cont(cid, 0, 0, 0)))
        t.daemon = True; _STOP[cid] = t; t.start()
    return r


def preset(cid, n, op="goto"):
    n = int(n)
    if not 1 <= n <= 255:
        raise ValueError("preset 1..255")
    if op == "goto":
        r = _req(cid, "PUT", f"/ISAPI/PTZCtrl/channels/1/presets/{n}/goto")
    elif op == "set":
        r = _req(cid, "PUT", f"/ISAPI/PTZCtrl/channels/1/presets/{n}", f"<PTZPreset {_NS}><id>{n}</id><presetName>Preset {n}</presetName></PTZPreset>")
    else:
        raise ValueError("op")
    print("ptz preset", cid, op, n, r and r[0], flush=True)
    return {"ok": bool(r and r[0] == 200), "code": r[0] if r else None}


def api(j):
    cid = int(j.get("cam"))
    if cid not in list_ptz():
        raise ValueError("not a ptz camera")
    cmd = str(j.get("cmd", ""))
    if cmd == "move":
        return move(cid, float(j.get("pan", 0)), float(j.get("tilt", 0)), float(j.get("zoom", 0)), j.get("duration"))
    if cmd == "stop":
        return stop(cid)
    if cmd in ("preset_goto", "preset_set"):
        return preset(cid, j.get("preset"), cmd.split("_")[1])
    raise ValueError("bad cmd")


# ---------- HA (MQTT) ----------
def announce():
    import mqttha
    for cid in list_ptz():
        c = cams.get_cam(cid)
        dev = {"identifiers": [f"catvision_cam{cid}"], "name": f"CatVision {c['name']}", "manufacturer": "CatVision"}
        for k, nm, ic in (("up", "PTZ w gore", "mdi:arrow-up-bold"), ("down", "PTZ w dol", "mdi:arrow-down-bold"), ("left", "PTZ w lewo", "mdi:arrow-left-bold"),
                          ("right", "PTZ w prawo", "mdi:arrow-right-bold"), ("stop", "PTZ stop", "mdi:stop")):
            mqttha.publish(f"homeassistant/button/catvision_{cid}_ptz_{k}/config", json.dumps({
                "name": nm, "unique_id": f"catvision_{cid}_ptz_{k}", "command_topic": f"{mqttha.PREFIX}/{cid}/cmd/ptz_{k}", "payload_press": "PRESS",
                "icon": ic, "device": dev, "availability_topic": f"{mqttha.PREFIX}/status"}), True)
        pr = presets(cid)
        opts = [str(p["id"]) for p in pr]
        mqttha.publish(f"homeassistant/select/catvision_{cid}_ptz_preset/config", json.dumps({
            "name": "PTZ preset", "unique_id": f"catvision_{cid}_ptz_preset", "command_topic": f"{mqttha.PREFIX}/{cid}/cmd/ptz_preset",
            "state_topic": f"{mqttha.PREFIX}/{cid}/ptz_preset", "options": opts or ["brak"], "icon": "mdi:cctv", "device": dev,
            "availability_topic": f"{mqttha.PREFIX}/status"}), True)


def command(cid, act, payload):
    """Komenda MQTT catvision/<cid>/cmd/ptz_*. Zwraca True gdy obsluzone."""
    if not act.startswith("ptz_"):
        return False
    import mqttha
    cid = int(cid)
    if cid not in list_ptz():
        return True
    a = act[4:]
    if a in _DIRS and payload.strip().upper() == "PRESS":
        p, t = _DIRS[a]
        move(cid, p * 50, t * 50, 0, 0.6)
    elif a == "stop" and payload.strip().upper() == "PRESS":
        stop(cid)
    elif a == "preset" and payload.strip().isdigit():
        if preset(cid, payload.strip())["ok"]:
            mqttha.publish(f"{mqttha.PREFIX}/{cid}/ptz_preset", payload.strip(), True)
    return True
