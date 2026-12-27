"""Surowe odpowiedzi kamer do pakietu debug (Export debug): cameras/cam<N>/*.xml.

Tylko GET (ISAPI) i odczyty Get* (ONVIF). Celowo bez zasobow z poswiadczeniami (uzytkownicy, siec/Wi-Fi, poczta, FTP, SNMP).
Kazdy katalog kamery ma index.txt z kodami odpowiedzi - brak funkcji (403/404) tez jest informacja."""
import re, time
from concurrent.futures import ThreadPoolExecutor
import cams

_CH = "/ISAPI/System/Video/inputs/channels/1"
ISAPI_PATHS = [
    "/ISAPI/System/deviceInfo", "/ISAPI/System/capabilities", "/ISAPI/System/time",
    "/ISAPI/System/Video/inputs/channels", _CH + "/overlays", _CH + "/privacyMask",
    _CH + "/motionDetection", _CH + "/motionDetection/capabilities", _CH + "/motionDetection/layout",
    _CH + "/motionDetection/layout/capabilities", _CH + "/motionDetectionExt",
    _CH + "/tamperDetection", _CH + "/tamperDetection/capabilities",
    "/ISAPI/Streaming/channels", "/ISAPI/Streaming/channels/101/capabilities", "/ISAPI/Streaming/channels/102/capabilities",
    "/ISAPI/Image/channels/1", "/ISAPI/Image/channels/1/capabilities",
    "/ISAPI/System/Audio/channels", "/ISAPI/System/TwoWayAudio/channels", "/ISAPI/System/IO/inputs", "/ISAPI/System/IO/outputs",
    "/ISAPI/Event/capabilities", "/ISAPI/Event/triggers", "/ISAPI/Event/triggers/VMD-1",
    "/ISAPI/Event/schedules/motionDetections/VMD_video1", "/ISAPI/Event/notification/httpHosts",
    "/ISAPI/Smart/capabilities", "/ISAPI/Smart/LineDetection/1", "/ISAPI/Smart/LineDetection/1/capabilities",
    "/ISAPI/Smart/FieldDetection/1", "/ISAPI/Smart/FieldDetection/1/capabilities",
    "/ISAPI/Smart/regionEntrance/1", "/ISAPI/Smart/regionExiting/1", "/ISAPI/Smart/FaceDetect/1",
    "/ISAPI/Smart/SceneChangeDetection/1", "/ISAPI/WLAlarm/PIR",
    "/ISAPI/Intelligent/channels/1/capabilities", "/ISAPI/ITC/capability",
    "/ISAPI/PTZCtrl/channels/1/capabilities", "/ISAPI/ContentMgmt/Storage",
]

_NS = ('xmlns:tds="http://www.onvif.org/ver10/device/wsdl" xmlns:trt="http://www.onvif.org/ver10/media/wsdl"')
ONVIF_PORTS = (80, 8000, 8899, 2020, 8080)


def _fname(path):
    return re.sub(r"[^A-Za-z0-9]+", "_", path.replace("/ISAPI/", "")).strip("_") + ".xml"


def _isapi(cid, files, index):
    import camproxy
    dead = 0
    for path in ISAPI_PATHS:
        r = camproxy.cam_isapi(cid, "GET", path, quiet=True)
        if r is None:
            dead += 1
            index.append("---  %s (no response / auth)" % path)
            if dead >= 3:
                index.append("stopped: camera unreachable, no credentials or login rejected")
                return
            continue
        dead = 0
        index.append("%d  %s -> %s" % (r[0], path, _fname(path)))
        files[_fname(path)] = r[1]


def _onvif(c, files, index):
    import onvif
    for port in ONVIF_PORTS:
        url = "http://%s:%d/onvif/device_service" % (c["ip"], port)
        try:
            onvif._call(url, "<tds:GetSystemDateAndTime/>", timeout=3)
            break
        except onvif.OnvifError:
            pass
    else:
        index.append("ONVIF: no answer on ports %s" % (ONVIF_PORTS,))
        return
    index.append("ONVIF port %d" % port)
    skew = onvif.clock_skew(url)

    def get(name, target, body):
        try:
            r = onvif._call(target, body, c.get("user") or "", c.get("password") or "", skew)
        except onvif.OnvifError as e:
            index.append("ERR  %s: %s" % (name, e))
            return ""
        files["onvif_%s.xml" % name] = r
        index.append("OK   %s -> onvif_%s.xml" % (name, name))
        return r

    get("DeviceInformation", url, "<tds:GetDeviceInformation/>")
    get("Capabilities", url, "<tds:GetCapabilities><tds:Category>All</tds:Category></tds:GetCapabilities>")
    s = get("Services", url, "<tds:GetServices><tds:IncludeCapability>true</tds:IncludeCapability></tds:GetServices>")
    media = url
    for svc in re.findall(r"<Service>(.*?)</Service>", s, re.S):
        if "ver10/media" in onvif._tag(svc, "Namespace"):
            media = onvif._fix(onvif._unesc(onvif._tag(svc, "XAddr")), c["ip"], port)
    get("Profiles", media, "<trt:GetProfiles/>")
    get("VideoSources", media, "<trt:GetVideoSources/>")


def _one(c):
    files, index = {}, []
    proto = c.get("proto") or "ISAPI"
    index.append("cam %s, proto %s, %s" % (c["id"], proto, time.strftime("%Y-%m-%d %H:%M:%S %z")))
    try:
        if not c.get("ip"):
            index.append("no IP address (URL-only camera)")
        elif not c.get("password"):
            index.append("no credentials saved")
        else:
            if proto != "ONVIF":
                _isapi(c["id"], files, index)
            if proto != "ISAPI":
                if not cams.auth_blocked(c["id"]):
                    _onvif(c, files, index)
    except Exception as e:
        index.append("error: %r" % e)
    files["index.txt"] = "\n".join(index) + "\n"
    return c["id"], files


def collect():
    """{sciezka w ZIP: tekst} dla wszystkich wlaczonych kamer (kamery rownolegle)."""
    cl = [c for c in cams.list_cams() if c.get("enabled", 1)]
    if not cl:
        return {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        return {"cameras/cam%s/%s" % (cid, n): t for cid, files in ex.map(_one, cl) for n, t in files.items()}
