"""Odpowiedzi ISAPI generowane/statyczne: dynamic(), REAL (isapi_real.json), UNSUPPORTED, status(), Security/Authentication."""
import json, os, re, time, secrets
from urllib.parse import urlparse, parse_qs
from xml.sax.saxutils import escape

import db as _dbm
import conf, mailer, mqttha, auth
import cams, playback, storage
import camproxy
import isapi_common
import poc_api


def dynamic(path, query=""):
    r = storage.handle("GET", path) or storage.tracks_handle("GET", path) or storage.snap_handle("GET", path)
    if r:
        return r
    if isapi_common.RE_UPERM.match(path):
        return isapi_common._x("UserPermission", "<userID>1</userID><userType>Administrator</userType>")
    m = camproxy.RE_VL.match(path)
    if m:
        return 200, camproxy.videoloss_get(m.group(1))
    if path == "/ISAPI/System/Network/mailing":
        return 200, mailer.to_xml()
    if path == "/ISAPI/System/Network/mailing/capabilities":
        return 200, mailer.cap_xml()
    m = isapi_common.RE_CP.match(path)
    if m:
        if not m.group(1):
            return 200, cams.cp_list_xml()
        n = int(m.group(1))
        if not 1 <= n <= cams.CUSTOM_N:
            return 400, status(5, "Invalid custom protocol id", path)
        return 200, (cams.cp_cap_xml(n) if m.group(2) else cams.cp_xml(n))
    m = isapi_common.RE_PROXY.match(path)
    if m:
        return cams.xml_input_proxy_one(int(m.group(1)))
    m = camproxy.RE_INTL.match(path)
    if m:
        r = camproxy.cam_isapi(m.group(1), "GET", "/ISAPI/Intelligent/channels/1" + m.group(2) + (("?" + query) if query else ""))
        if r:
            return r
    m = camproxy.RE_EXC.match(path)
    if m:
        return camproxy.exc_get(m.group(1))
    m = camproxy.RE_TWA.match(path)
    if m:
        r = camproxy.cam_isapi(m.group(1), "GET", f"/ISAPI/System/TwoWayAudio/channels/1{m.group(2) or ''}")
        if r:
            return (r[0], re.sub(r"(<id>)\d+(</id>)", rf"\g<1>{m.group(1)}\2", r[1], 1))
    m = camproxy.RE_STREAMX.match(path)
    if m:
        r = camproxy.stream_pass("GET", m)
        if r:
            return r
        if not m.group(2):
            return cams.xml_streaming_one(m.group(1))
    m = camproxy.RE_CHX.match(path)
    if m:
        r = camproxy.cam_isapi(m.group(1), "GET", camproxy.cam_path(None, m))
        if r:
            return r
        return camproxy.chx_get(m.group(1), m.group(2))
    m = camproxy.RE_TMP.match(path)
    if m:
        return camproxy.tmp_get(m)
    r = camproxy.smart_proxy("GET", path, query)
    if r and re.match(r"^/ISAPI/Smart/|^/ISAPI/Event/(?:triggers|schedules)/", path) and not (camproxy.RE_TMP.match(path) or camproxy.RE_EVT.match(path)):
        return r
    m = camproxy.RE_CAP.match(path)
    if m:
        if not m.group(1):
            r = camproxy.caps_merged(path)
            if r:
                return r
        r = camproxy.cam_isapi(m.group(1) or "1", "GET", "/ISAPI/Event/channels/1/capabilities" if m.group(1) else path)
        if r and r[0] == 200:
            return r
    m = camproxy.RE_EVT.match(path)
    if m:
        cid, cp = camproxy.evt_target(m, path)
        r = camproxy.cam_isapi(cid, "GET", cp)
        return r if r else None
    m = camproxy.RE_MODE.match(path)
    if m:
        r = camproxy.cam_isapi(m.group(1), "GET", "/ISAPI/Image/channels/1/" + m.group(2))
        if r:
            return r
        return 200, isapi_common._x(m.group(2), "<enabled>false</enabled>")
    m = camproxy.RE_IMG.match(path)
    if m:
        r = camproxy.cam_isapi(m.group(1), "GET", camproxy.cam_path(m, None))
        if r:
            return r if m.group(2) else camproxy.img_color_first(*r)
        return camproxy.img_xml(m.group(1), bool(m.group(2)))
    return None
try:   # odpowiedzi statyczne zebrane z prawdziwego urzadzenia (bez danych specyficznych: MAC/IP/serial)
    import json as _json
    REAL = _json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "isapi_real.json"), encoding="utf-8"))
except (OSError, ValueError):
    REAL = {}
REAL404 = ("/ISAPI/Intelligent/AIOpenPlatform/algorithmModel/management", "/ISAPI/Event/PTEventCfg",
           "/ISAPI/ContentMgmt/audioChannel/GetAudioChannelList", "/ISAPI/System/InformedConsentMgr/AuthorizeMicAcquisitionParam",
           "/ISAPI/System/Video/outputs/PreviewSwitch/capabilities", "/ISAPI/System/Network/telnetd",
           "/ISAPI/Intelligent/FDLib/capabilities", "/ISAPI/System/algorithmsVersion",
           "/ISAPI/ContentMgmt/workmode/capabilities", "/ISAPI/System/externalDevice/capabilities")
# funkcje sprzetowe/chmurowe, ktorych PoC nie ma - prawdziwy rejestrator odpowiada 404/notSupport, wiec nie logujemy ich jako braki
UNSUPPORTED = re.compile(r"^/ISAPI/(System/(IO/outputs/capabilities|deviceInfo/capabilities|Hardware|downloadHelp/capabilities|"
    r"Video/inputs/MotionDetectionResolution|Network/(intelligentBoost|EZVIZ|platformAccessFilter/capabilities|interfaces|SIP|Email/OutlookEmailList|Bond))"
    r"|Security/(adminAccesses/capabilities|previewLinkNum/capabilities|extern/capabilities)"
    r"|Event/triggers/notifications/channels/(whiteLightAlarm|AudioAlarm)"
    r"|Event/notification/Streaming/\d+/capabilities|ContentMgmt/IOProxy/outputs)")
MISS_LOG = os.environ.get("MISS_LOG", os.path.join(os.path.dirname(os.path.abspath(__file__)), "misses.log"))


def miss(method, path):
    with open(MISS_LOG, "a") as f:
        f.write(f"{method} {path}\n")


def status(code, text, sub=""):
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<ResponseStatus {isapi_common.NS}>'
            f'<requestURL>{escape(sub)}</requestURL><statusCode>{code}</statusCode>'
            f'<statusString>{escape(text)}</statusString></ResponseStatus>')


# --- Security > Authentication (webCertificate / RTSPCertificate), trwale w /data/auth.json ---
_AUTH_F = os.path.join(os.environ.get("DATA_DIR_IN", "/data"), "auth.json")
def _auth_get():
    try:
        import json as _j
        return _j.load(open(_AUTH_F))
    except Exception:
        return {}
def _auth_set(k, v):
    import json as _j
    d = _auth_get(); d[k] = v
    try:
        _j.dump(d, open(_AUTH_F, "w"))
    except Exception:
        pass
_SEC_NS = 'xmlns="http://www.std-cgi.com/ver20/XMLSchema" version="1.0"'
def _auth_xml(path):
    d = _auth_get()
    if path == "/ISAPI/Security/webCertificate":
        return '<?xml version="1.0" encoding="UTF-8"?>\n<WebCertificate %s><CertificateType>%s</CertificateType></WebCertificate>' % (_SEC_NS, d.get("web", "digest/basic"))
    if path == "/ISAPI/Security/RTSPCertificate":
        return '<?xml version="1.0" encoding="UTF-8"?>\n<RTSPCertificate %s><certificateType>%s</certificateType></RTSPCertificate>' % (_SEC_NS, d.get("rtsp", "digest/basic"))
    if path == "/ISAPI/Security/RTSPCertificate/capabilities":
        return '<?xml version="1.0" encoding="UTF-8"?>\n<RTSPCertificateCap %s><certificateType opt="digest,digest/basic" def="digest">%s</certificateType></RTSPCertificateCap>' % (_SEC_NS, d.get("rtsp", "digest/basic"))
    if path == "/ISAPI/Security/capabilities":
        return ('<?xml version="1.0" encoding="UTF-8"?>\n<SecurityCap %s><supportUserLock>false</supportUserLock>'
                '<WebCertificateCap><CertificateType opt="digest,digest/basic">%s</CertificateType></WebCertificateCap></SecurityCap>') % (_SEC_NS, d.get("web", "digest/basic"))
    return None
