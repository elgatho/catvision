"""Konfiguracja domofonu z HA (F4): czas otwarcia, glosnosci, komunikat glosowy, stale otwarta, restart.
Odczyt z urzadzenia (GET) -> catvision/<cid>/cfg/<nazwa> (retain); zapis tylko na komende z HA, po zapisie ponowny GET i publikacja stanu."""
import json, re, time
import camproxy

_NS = 'xmlns="http://www.isapi.org/ver20/XMLSchema"'
_TAG = lambda x, t: (re.search(r"<%s>([^<]*)</%s>" % (t, t), x) or [None, None])[1]
# nazwa -> (typ, etykieta, ikona, parametry discovery); zakresy z /capabilities urzadzenia (2026-11-26)
ENT = {
    "open_duration": ("number", "Czas otwarcia zamka [s]", "mdi:timer-lock-open", {"min": 1, "max": 255, "step": 1, "unit_of_measurement": "s"}),
    "speaker_volume": ("number", "Glosnosc glosnika", "mdi:volume-high", {"min": 0, "max": 10, "step": 1}),
    "talk_volume": ("number", "Glosnosc rozmowy", "mdi:account-voice", {"min": 0, "max": 10, "step": 1}),
    "mic_volume": ("number", "Czulosc mikrofonu", "mdi:microphone", {"min": 0, "max": 10, "step": 1}),
    "voice_prompt": ("switch", "Komunikat glosowy przy otwarciu", "mdi:message-voice", {}),
    "voice_prompt_type": ("select", "Typ komunikatu glosowego", "mdi:message-text", {"options": ["long", "short", "doorIsOpen"]}),
    "breath_light": ("switch", "Podswietlenie oddychajace", "mdi:led-on", {}),
    "always_open": ("switch", "Furtka stale otwarta", "mdi:door-open", {}),
    "exit_button": ("switch", "Przycisk wyjscia", "mdi:exit-run", {}),
}
EXIT_IN = 4   # wejscie AI4: IOUseType openDoor|disable (AI3 nie da sie wylaczyc); steruje drzwiami 2 (COM2 = zamek furtki)
_IN_XML = '<IOInputPort version="2.0" %s><id>%d</id><name>AI%d</name><IOUseType>%s</IOUseType></IOInputPort>'

_STATE = {}   # cid -> {nazwa: wartosc}


def _lock():
    import intercom
    return intercom.LOCK_DOOR


def _get(cid, path):
    import intercom
    with intercom._LK:
        r = camproxy.cam_isapi(cid, "GET", path)
    return r[1] if r and r[0] == 200 else None


def _put(cid, path, body):
    import intercom
    with intercom._LK:
        r = camproxy.cam_isapi(cid, "PUT", path, body)
    return r


def read(cid):
    """GET wszystkich parametrow -> publikacja stanu (retain)."""
    import mqttha
    st = _STATE.setdefault(cid, {})
    x = _get(cid, f"/ISAPI/AccessControl/Door/param/{_lock()}")
    if x and _TAG(x, "openDuration"):
        st["open_duration"] = int(_TAG(x, "openDuration")); st["_door_xml"] = (_TAG(x, "doorName") or "", _TAG(x, "relayReverseEnabled") or "false")
    x = _get(cid, f"/ISAPI/System/IO/inputs/{EXIT_IN}")
    if x and _TAG(x, "IOUseType"):
        st["exit_button"] = "ON" if _TAG(x, "IOUseType") == "openDoor" else "OFF"
    x = _get(cid, "/ISAPI/System/Audio/AudioOut/channels/1")
    if x and _TAG(x, "volume"):
        st["speaker_volume"] = int(_TAG(x, "volume")); st["talk_volume"] = int(_TAG(x, "talkVolume") or 0)
    x = _get(cid, "/ISAPI/System/Audio/AudioIn/channels/1")
    if x and _TAG(x, "volume"):
        st["mic_volume"] = int(_TAG(x, "volume"))
    x = _get(cid, "/ISAPI/AccessControl/AcsCfg?format=json")
    try:
        a = json.loads(x)["AcsCfg"] if x else {}
    except (ValueError, KeyError):
        a = {}
    x = _get(cid, "/ISAPI/System/IndicatorLight/AmbientLightParams?format=json")
    try:
        b = json.loads(x)
        b = b.get("AmbientLightParams", b) if x else {}
        if "breathLightEnabled" in b:
            st["breath_light"] = "ON" if b["breathLightEnabled"] else "OFF"
    except (ValueError, AttributeError):
        pass
    if "openDoorVoicePromptEnabled" in a:
        st["voice_prompt"] = "ON" if a["openDoorVoicePromptEnabled"] else "OFF"
        st["voice_prompt_type"] = a.get("openDoorVoicePromptType")
    for k, v in st.items():
        if not k.startswith("_") and v is not None:
            mqttha.publish(f"{mqttha.PREFIX}/{cid}/cfg/{k}", str(v), True)


def announce(cid, dev):
    import mqttha
    for k, (kind, name, icon, extra) in ENT.items():
        d = {"name": name, "unique_id": f"catvision_{cid}_{k}", "state_topic": f"{mqttha.PREFIX}/{cid}/cfg/{k}", "command_topic": f"{mqttha.PREFIX}/{cid}/cmd/{k}",
             "icon": icon, "entity_category": "config", "device": dev, "availability_topic": f"{mqttha.PREFIX}/status"}
        if kind == "number":
            d.update({"min": extra["min"], "max": extra["max"], "step": extra["step"], "mode": "box"})
            if "unit_of_measurement" in extra:
                d["unit_of_measurement"] = extra["unit_of_measurement"]
        elif kind == "select":
            d["options"] = extra["options"]
        elif kind == "switch":
            d.update({"payload_on": "ON", "payload_off": "OFF"})
            if k == "always_open":
                d["optimistic"] = True   # urzadzenie nie raportuje alwaysOpen (doorStatus=4 bez kontaktronu)
        mqttha.publish(f"homeassistant/{kind}/catvision_{cid}_{k}/config", json.dumps(d), True)
    mqttha.publish("homeassistant/button/catvision_%s_reboot/config" % cid, json.dumps({
        "name": "Restart domofonu", "unique_id": f"catvision_{cid}_reboot", "command_topic": f"{mqttha.PREFIX}/{cid}/cmd/reboot", "payload_press": "PRESS",
        "device_class": "restart", "entity_category": "config", "device": dev, "availability_topic": f"{mqttha.PREFIX}/status"}), True)


def command(cid, act, payload):
    """Obsluga komend konfiguracji. Zwraca (obsluzone, wynik|None)."""
    import intercom
    p = payload.strip()
    st = _STATE.setdefault(cid, {})
    ok = None
    if act == "reboot":
        if p.upper() != "PRESS":
            return True, None
        r = _put(cid, "/ISAPI/System/reboot", "")
        return True, ("ok" if r and r[0] == 200 else f"blad: {r and r[0]}")
    if act not in ENT:
        return False, None
    if st.get("_door_xml") is None:
        read(cid)
    if act == "open_duration":
        v = int(float(p)); nm, rev = st.get("_door_xml") or ("furtka", "false")
        r = _put(cid, f"/ISAPI/AccessControl/Door/param/{_lock()}", f'<DoorParam version="2.0" {_NS}><doorName>{nm}</doorName><openDuration>{v}</openDuration><relayReverseEnabled>{rev}</relayReverseEnabled></DoorParam>')
    elif act in ("speaker_volume", "talk_volume"):
        sp = int(float(p)) if act == "speaker_volume" else st.get("speaker_volume", 7)
        tk = int(float(p)) if act == "talk_volume" else st.get("talk_volume", 7)
        r = _put(cid, "/ISAPI/System/Audio/AudioOut/channels/1", f'<AudioOut version="2.0" {_NS}><id>1</id><AudioOutVolumelist><AudioOutVlome><type>audioOutput</type><talkVolume>{tk}</talkVolume><volume>{sp}</volume></AudioOutVlome></AudioOutVolumelist></AudioOut>')
    elif act == "mic_volume":
        r = _put(cid, "/ISAPI/System/Audio/AudioIn/channels/1", f'<AudioIn version="2.0" {_NS}><id>1</id><AudioInVolumelist><AudioInVlome><type>audioInput</type><volume>{int(float(p))}</volume></AudioInVlome></AudioInVolumelist></AudioIn>')
    elif act in ("voice_prompt", "voice_prompt_type"):
        en = (p.upper() == "ON") if act == "voice_prompt" else (st.get("voice_prompt") == "ON")
        ty = p if act == "voice_prompt_type" else (st.get("voice_prompt_type") or "doorIsOpen")
        if ty not in ENT["voice_prompt_type"][3]["options"]:
            return True, f"blad: typ {ty}"
        with intercom._LK:
            r = camproxy.cam_isapi(cid, "PUT", "/ISAPI/AccessControl/AcsCfg?format=json", json.dumps({"AcsCfg": {"openDoorVoicePromptEnabled": en, "openDoorVoicePromptType": ty}}))
    elif act == "breath_light":
        with intercom._LK:
            r = camproxy.cam_isapi(cid, "PUT", "/ISAPI/System/IndicatorLight/AmbientLightParams?format=json", json.dumps({"enabled": True, "breathLightEnabled": p.upper() == "ON"}))
    elif act == "exit_button":
        r = _put(cid, f"/ISAPI/System/IO/inputs/{EXIT_IN}", _IN_XML % (_NS, EXIT_IN, EXIT_IN, "openDoor" if p.upper() == "ON" else "disable"))
    elif act == "always_open":
        r = intercom.door(cid, intercom.LOCK_DOOR, "alwaysOpen" if p.upper() == "ON" else "resume")
        r = (200, "") if r["ok"] else (r["code"], "")
        if r[0] == 200:
            import mqttha
            mqttha.publish(f"{mqttha.PREFIX}/{cid}/cfg/always_open", "ON" if p.upper() == "ON" else "OFF", True)
    res = "ok" if r and r[0] == 200 else f"blad: {r and r[0]}"
    print("intercom cfg", cid, act, p, res, flush=True)
    time.sleep(0.5); read(cid)   # ponowny GET = stan prawdziwy
    return True, res
