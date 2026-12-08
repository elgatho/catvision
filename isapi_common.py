"""Wspolne: State, szyfrowanie hasla sesji, _x(), STATIC (odpowiedzi statyczne ISAPI)."""
import subprocess, json, threading, time, sys, argparse, hashlib, os, secrets, re, mimetypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from xml.sax.saxutils import escape

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db as _dbm
import conf
import mailer, mqttha
import cams, playback, storage
import camproxy
import http_core

NS = 'xmlns="http://www.hikvision.com/ver20/XMLSchema" version="2.0"'
ITERATIONS = 100
IRREVERSIBLE = True


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def encode_pwd(password, challenge, user, salt, iterations, irreversible):
    """Port 1:1 funkcji encodePwd z lib/utils.js."""
    if irreversible:
        i = sha256(user + salt + password)
        i = sha256(i + challenge)
        for _ in range(2, iterations):
            i = sha256(i)
    else:
        i = sha256(password) + challenge
        for _ in range(1, iterations):
            i = sha256(i)
    return i


class State:
    user = "admin"
    password = ""
    salt = secrets.token_hex(16)
    pending = {}   # sessionID -> challenge
    sessions = set()
    nonces = set()


def _x(tag, inner=""):
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<{tag} {NS}>{inner}</{tag}>'


# push alertow do HA: domyslnie WYLACZONY; adres z ALERT_HOST albo z PUT /ISAPI/Event/notification/httpHosts
HTTP_HOST = {"url": "/api/hikvision", "ipAddress": os.environ.get("ALERT_HOST", ""), "portNo": os.environ.get("ALERT_PORT", "80")}


def _host_xml(lst):
    h = HTTP_HOST
    n = ('<HttpHostNotification version="1.0" xmlns="urn:psialliance-org"><id>1</id><url>%s</url><protocolType>HTTP</protocolType>'
         '<parameterFormatType>XML</parameterFormatType><addressingFormatType>ipaddress</addressingFormatType><ipAddress>%s</ipAddress>'
         '<portNo>%s</portNo><httpAuthenticationMethod>none</httpAuthenticationMethod></HttpHostNotification>'
         % (escape(h["url"]), escape(h["ipAddress"]), escape(h["portNo"])))
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<HttpHostNotificationList version="1.0" xmlns="urn:psialliance-org">' + n + '</HttpHostNotificationList>') if lst else '<?xml version="1.0" encoding="UTF-8"?>\n' + n


# Statyczne odpowiedzi (GET) - uzupelniane na podstawie zapytan z misses.log i websdk_endpoints.tsv
STATIC = {
    "/SDK/language": lambda: _x("Language", "<language>en</language>"),
    "/SDK/activateStatus": lambda: _x("ActivateStatus", "<Activated>true</Activated>"),
    "/SDK/capabilities": lambda: _x("SDKCapabilities", ""),
    "/ISAPI/Security/capabilities": lambda: _x("SecurityCap", "<supportUserLock>false</supportUserLock>"),
    "/ISAPI/System/deviceInfo": lambda: _x(
        "DeviceInfo",
        "<deviceName>NVR-PoC</deviceName><deviceID>0000-0001</deviceID><telecontrolID>255</telecontrolID>"
        "<model>K21B2-PoC</model><serialNumber>PoC0000000001</serialNumber>"
        "<macAddress>00:00:00:00:00:01</macAddress><firmwareVersion>V4.73.110</firmwareVersion>"
        "<firmwareReleasedDate>build 251216</firmwareReleasedDate><encoderVersion>V5.0</encoderVersion>"
        "<encoderReleasedDate>build 251216</encoderReleasedDate><deviceType>NVR</deviceType>"),
    "/ISAPI/System/capabilities": lambda: _x("DeviceCap", "<SysCap><isSupportAtm>false</isSupportAtm><isSupportExtHdCfg>true</isSupportExtHdCfg></SysCap><RacmCap><inputProxyNums>16</inputProxyNums><isSupportZeroChan>false</isSupportZeroChan></RacmCap><TestCap><isSupportEmailTest>true</isSupportEmailTest></TestCap><VideoCap><videoInputPortNums>0</videoInputPortNums></VideoCap><IOCap><IOInputPortNums>0</IOInputPortNums><IOOutputPortNums>0</IOOutputPortNums></IOCap><isSupportHolidy>true</isSupportHolidy>"),
    "/ISAPI/System/Holidays": lambda: _x("HolidayList", ""),
    "/ISAPI/Event/notification/httpHosts": lambda: _host_xml(True),
    "/ISAPI/Event/notification/httpHosts/1": lambda: _host_xml(False),
    "/ISAPI/Event/triggers": lambda: camproxy.event_triggers_xml(),
    "/ISAPI/ContentMgmt/Capabilities": lambda: _x("RacmCap", "<inputProxyNums>16</inputProxyNums><isSupportActivateIpc>false</isSupportActivateIpc><isSupportCheckPassword>false</isSupportCheckPassword><customProtocolNums>16</customProtocolNums><isSupportLinkToIPCWeb>false</isSupportLinkToIPCWeb>"),
    "/ISAPI/ContentMgmt/sourceSupport": lambda: _x("MediaDeviceSourceList", "<MediaDeviceSource><MediaDeviceMfgr>ISAPI</MediaDeviceMfgr><MediaDeviceModel>ISAPI</MediaDeviceModel></MediaDeviceSource><MediaDeviceSource><MediaDeviceMfgr>ONVIF</MediaDeviceMfgr><MediaDeviceMgmtMode>simple</MediaDeviceMgmtMode><MediaDeviceModel>ONVIF compatible IP Camera</MediaDeviceModel></MediaDeviceSource>" + cams.cp_source_support()),
    "/ISAPI/Security/sessionHeartbeat": lambda: http_core.status(1, "OK"),
    "/ISAPI/ContentMgmt/InputProxy/channels": cams.xml_input_proxy_list,
    "/ISAPI/ContentMgmt/InputProxy/channels/status": cams.xml_status_list,
    "/ISAPI/Security/adminAccesses": lambda: ('<?xml version="1.0" encoding="UTF-8"?>\n<AdminAccessProtocolList xmlns="http://www.hikvision.com/ver20/XMLSchema" version="2.0">'
        + "".join(f"<AdminAccessProtocol><id>{i}</id><enabled>true</enabled><protocol>{p}</protocol><portNo>{n}</portNo></AdminAccessProtocol>"
                  for i, (p, n) in enumerate([("HTTP", 8080), ("HTTPS", 443), ("DEV_MANAGE", 8000), ("RTSP", 7681)], 1))
        + "</AdminAccessProtocolList>"),
    "/ISAPI/Streaming/channels": cams.xml_streaming_list,
    "/ISAPI/ContentMgmt/StreamingProxy/channels": cams.xml_streaming_list,
    "/ISAPI/System/Video/inputs/channels": lambda: cams.empty_list("VideoInputChannelList"),
    "/ISAPI/System/IO/inputs": lambda: cams.empty_list("IOInputPortList"),
    "/ISAPI/System/IO/outputs": lambda: cams.empty_list("IOOutputPortList"),
    "/ISAPI/ContentMgmt/ZeroVideo/channels": lambda: cams.empty_list("ZeroVideoChannelList"),
    "/ISAPI/System/TwoWayAudio/channels": lambda: cams.empty_list("TwoWayAudioChannelList"),
    "/ISAPI/System/Network/PPPoE/1/status": lambda: _x("PPPoEStatus", "<status>disconnected</status>"),
    "/ISAPI/System/Network/UPnP/ports/status": lambda: _x("UPnPPortStatusList", ""),
    "/ISAPI/System/Network/capabilities": lambda: _x("NetworkCap", "<isSupportWireless>false</isSupportWireless><isSupportPPPoE>false</isSupportPPPoE><isSupportDDNS>false</isSupportDDNS><isSupportNTP>true</isSupportNTP><isSupportUPnP>false</isSupportUPnP>"),
    "/ISAPI/System/Network/GB28181Service/capabilities": lambda: _x("GB28181ServiceCap", "<isSupportGB28181>false</isSupportGB28181>"),
    "/ISAPI/System/Network/Integrate/capabilities": lambda: _x("IntegrateCap", ""),
    "/ISAPI/Custom/ParamConfiguration/capabilities": lambda: _x("ParamConfigurationCap", ""),
    "/ISAPI/ContentMgmt/Cluster/capabilities": lambda: _x("ClusterCap", "<isSupportCluster>false</isSupportCluster>"),
    "/ISAPI/AUXInfo/attributes/Channels": lambda: cams.empty_list("AUXInfoChannelList"),
    "/ISAPI/Intelligent/channels/1/capabilities": lambda: _x("SVACap", "<isSupportSVAC>false</isSupportSVAC>"),
    "/ISAPI/System/SSDFileSystem/upgrade": lambda: http_core.status(4, "Not Supported", "/ISAPI/System/SSDFileSystem/upgrade"),
    "/ISAPI/PTZCtrl/channels/1/patrols": lambda: cams.empty_list("PTZPatrolList"),
    "/ISAPI/ContentMgmt/PTZCtrlProxy/channels/1/patterns": lambda: cams.empty_list("PTZPatternList"),
    "/ISAPI/Event/capabilities": lambda: _x("EventCap", "<isSupportChannelEventCap>false</isSupportChannelEventCap>"
                                      + "".join("<%s>true</%s>" % (t, t) for t, _ in camproxy.EXC_CAP)),
}

RE_UPERM = re.compile(r"^/ISAPI/Security/UserPermission/(\d+)$")
STATIC["/ISAPI/Security/users"] = lambda: _x("UserList", "".join("<User><id>%d</id><userName>%s</userName><userLevel>%s</userLevel></User>" % (i + 1, u["name"], u["level"]) for i, u in enumerate(__import__("auth").public())))
RE_CP = re.compile(r"^/ISAPI/ContentMgmt/InputProxy/customProtocols(?:/(\d+)(/capabilities)?)?$")
RE_PROXY = re.compile(r"^/ISAPI/(?:ContentMgmt/InputProxy|System/Video/inputs)/channels/(\d+)$")
