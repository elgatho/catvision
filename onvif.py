"""ONVIF (Profile S/T) bez zaleznosci: SOAP przez urllib, WS-Security UsernameToken (PasswordDigest) z korekta zegara kamery."""
import base64, hashlib, os, re, time, urllib.request, urllib.error
from datetime import datetime, timezone
from xml.sax.saxutils import escape
from urllib.parse import urlparse, quote

NS = ('xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:tds="http://www.onvif.org/ver10/device/wsdl" '
      'xmlns:trt="http://www.onvif.org/ver10/media/wsdl" xmlns:tr2="http://www.onvif.org/ver20/media/wsdl" '
      'xmlns:tt="http://www.onvif.org/ver10/schema"')


class OnvifError(Exception):
    pass


def _strip(x):
    return re.sub(r"<(/?)[A-Za-z0-9_]+:", r"<\1", x)


def _tag(x, name):
    m = re.search(r"<%s(?:\s[^>]*)?>(.*?)</%s>" % (name, name), x, re.S)
    return m.group(1).strip() if m else ""


def _unesc(s):
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def _call(url, body, user=None, pw=None, skew=0.0, timeout=6):
    hdr = ""
    if user:
        nonce = os.urandom(16)
        created = datetime.fromtimestamp(time.time() + skew, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        dig = base64.b64encode(hashlib.sha1(nonce + created.encode() + pw.encode()).digest()).decode()
        hdr = ('<s:Header><Security xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd" s:mustUnderstand="1">'
               '<UsernameToken><Username>%s</Username><Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">%s</Password>'
               '<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">%s</Nonce>'
               '<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">%s</Created></UsernameToken></Security></s:Header>'
               % (escape(user), dig, base64.b64encode(nonce).decode(), created))
    env = '<?xml version="1.0" encoding="UTF-8"?><s:Envelope %s>%s<s:Body>%s</s:Body></s:Envelope>' % (NS, hdr, body)
    rq = urllib.request.Request(url, env.encode(), {"Content-Type": "application/soap+xml; charset=utf-8"})
    try:
        r = urllib.request.urlopen(rq, timeout=timeout).read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        r = e.read().decode("utf-8", "replace")
        if e.code in (401, 403) or "NotAuthorized" in r:
            raise OnvifError("authentication failed")
        if "<" not in r:
            raise OnvifError("HTTP %d" % e.code)
    except (urllib.error.URLError, OSError) as e:
        raise OnvifError("connection failed: %s" % getattr(e, "reason", e))
    r = _strip(r)
    if "<Fault>" in r:
        if "NotAuthorized" in r or "Sender not Authorized" in r:
            raise OnvifError("authentication failed")
        raise OnvifError("camera error: " + _unesc(_tag(_tag(r, "Fault"), "Text"))[:120])
    return r


def clock_skew(url):
    """Roznica zegara (kamera - NVR) w sekundach; GetSystemDateAndTime nie wymaga logowania."""
    try:
        r = _call(url, "<tds:GetSystemDateAndTime/>")
        u = _tag(r, "UTCDateTime")
        g = lambda n: int(_tag(u, n) or 0)
        t = datetime(g("Year"), g("Month"), g("Day"), g("Hour"), g("Minute"), g("Second"), tzinfo=timezone.utc).timestamp()
        return t - time.time()
    except Exception:
        return 0.0


def probe(host, port=80, user="", pw="", path="/onvif/device_service"):
    """Zwraca {info, profiles:[{token,name,codec,w,h,fps,uri}], main, sub, snap}. Rzuca OnvifError."""
    base = "http://%s:%d" % (host, int(port))
    dev = base + path
    skew = clock_skew(dev)
    r = _call(dev, "<tds:GetDeviceInformation/>", user, pw, skew)
    info = {k: _unesc(_tag(r, t)) for k, t in (("manufacturer", "Manufacturer"), ("model", "Model"), ("firmware", "FirmwareVersion"), ("serial", "SerialNumber"))}
    media = dev
    try:
        s = _call(dev, "<tds:GetServices><tds:IncludeCapability>false</tds:IncludeCapability></tds:GetServices>", user, pw, skew)
        for svc in re.findall(r"<Service>(.*?)</Service>", s, re.S):
            if "ver10/media" in _tag(svc, "Namespace"):
                media = _fix(_unesc(_tag(svc, "XAddr")), host, port)
    except OnvifError as e:
        if "authentication" in str(e):
            raise
    pr = _call(media, "<trt:GetProfiles/>", user, pw, skew)
    profs = []
    for m in re.finditer(r"<Profiles\s([^>]*)>(.*?)</Profiles>", pr, re.S):
        tok = re.search(r'token="([^"]+)"', m.group(1))
        if not tok:
            continue
        b = m.group(2)
        enc = _tag(b, "VideoEncoderConfiguration")
        res = _tag(enc, "Resolution")
        try:
            u = _call(media, "<trt:GetStreamUri><trt:StreamSetup><tt:Stream>RTP-Unicast</tt:Stream><tt:Transport><tt:Protocol>RTSP</tt:Protocol></tt:Transport></trt:StreamSetup>"
                             "<trt:ProfileToken>%s</trt:ProfileToken></trt:GetStreamUri>" % tok.group(1), user, pw, skew)
            uri = _fix_rtsp(_unesc(_tag(u, "Uri")), host)
        except OnvifError:
            uri = ""
        snap = ""
        try:
            sn = _call(media, "<trt:GetSnapshotUri><trt:ProfileToken>%s</trt:ProfileToken></trt:GetSnapshotUri>" % tok.group(1), user, pw, skew)
            snap = _unesc(_tag(sn, "Uri"))
        except OnvifError:
            pass
        profs.append({"token": tok.group(1), "name": _unesc(_tag(b, "Name")), "codec": _tag(enc, "Encoding"),
                      "w": int(_tag(res, "Width") or 0), "h": int(_tag(res, "Height") or 0),
                      "fps": float(_tag(_tag(enc, "RateControl"), "FrameRateLimit") or 0), "uri": uri, "snap": snap})
    ok = [p for p in profs if p["uri"]]
    ok.sort(key=lambda p: ("main" in p["name"].lower(), p["w"] * p["h"]), reverse=True)   # nazwa 'MainStream' ma pierwszenstwo (Dahua zglasza rozdzielczosci odwrotnie)
    main = ok[0] if ok else None
    sub = ok[-1] if len(ok) > 1 else None
    return {"info": info, "profiles": profs, "main": main, "sub": sub, "snap": (main or {}).get("snap", "")}


def _fix(url, host, port):
    """Kamery czesto zwracaja XAddr z wewnetrznym adresem - uzyj adresu, pod ktorym ja widzimy."""
    p = urlparse(url)
    if p.hostname != host:
        return "http://%s:%d%s" % (host, int(port), p.path or "/onvif/device_service")
    return url


def _fix_rtsp(url, host):
    p = urlparse(url)
    if not p.scheme.startswith("rtsp"):
        return ""
    netloc = "%s:%d" % (host, p.port) if p.port else host
    return "rtsp://%s%s%s" % (netloc, p.path or "/", ("?" + p.query) if p.query else "")
