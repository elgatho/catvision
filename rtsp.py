"""Minimalny serwer RTSP (TCP interleaved) + snapshot JPEG dla PoC. Zrodlo: kamera z cams.db (RTSP) lub wzor testowy FFmpeg.
Uzywany przez ws_stream.handle (port 7681 jest w adminAccesses jako RTSP) oraz /ISAPI/Streaming/channels/N/picture."""
import queue, threading
import os, re, socket, struct, subprocess, sys, tempfile, time
from urllib.parse import quote

FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
METHODS = (b"OPTIONS ", b"DESCRIBE ", b"SETUP ", b"PLAY ", b"TEARDOWN ", b"GET_PARAMETER ", b"ANNOUNCE ")


def _cam(ch):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cams
    c = cams.get_cam(ch)
    return c if c and c.get("ip") and c.get("user") and c.get("enabled", 1) else None


def _src_args(n):
    ch, st = divmod(n, 100)
    cam = _cam(ch)
    if cam:
        import camsrc
        return camsrc.input_args(cam, n), ["-c:v", "copy"]
    w, h = (1280, 720) if st == 1 else (640, 360)
    return (["-re", "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate=25"],
            ["-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-profile:v", "baseline", "-pix_fmt", "yuv420p", "-g", "25", "-bf", "0"])


def _isapi_picture(cam):
    """Snapshot prosto z ISAPI kamery (bez zajmowania slotu RTSP - domofon ma ich malo). None gdy sie nie uda."""
    import urllib.request
    base = "http://%s" % cam["ip"]
    pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    pm.add_password(None, base, cam.get("user") or "", cam.get("password") or "")
    op = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(pm), urllib.request.HTTPBasicAuthHandler(pm))
    try:
        with op.open(base + "/ISAPI/Streaming/channels/101/picture", timeout=8) as r:
            d = r.read()
        return d if d[:2] == b"\xff\xd8" else None
    except Exception:
        return None


def snapshot(n):
    cam = _cam(n // 100)
    if cam:
        try:
            import intercom
            if intercom.is_intercom(cam["id"]):
                jpg = _isapi_picture(cam)
                if jpg:
                    return jpg
        except Exception:
            pass
    pre, _ = _src_args(n)
    p = subprocess.run([FFMPEG, "-loglevel", "error", *pre, "-frames:v", "1", "-f", "image2", "-c:v", "mjpeg", "-"], capture_output=True, timeout=20)
    return p.stdout or None


_AUD = {}
_CODECS = {}


def _probe_codec(n):
    """Probe the source codec once. Real camera streams remain native; only test sources are synthetic."""
    if n in _CODECS and time.time() - _CODECS[n][0] < 300:
        return _CODECS[n][1]
    codec = "h264"
    cam = _cam(n // 100)
    if cam:
        try:
            pre, _ = _src_args(n)
            p = subprocess.run(["ffprobe", "-v", "error", *pre, "-select_streams", "v:0",
                                "-show_entries", "stream=codec_name", "-of", "csv=p=0"],
                               capture_output=True, timeout=25)
            name = p.stdout.decode(errors="replace").strip().lower()
            if "265" in name or "hevc" in name:
                codec = "h265"
            elif "264" in name or "avc" in name:
                codec = "h264"
        except Exception:
            pass
    _CODECS[n] = (time.time(), codec)
    return codec


def _has_audio(n):
    """Czy zrodlo (kamera) ma dzwiek - sprawdzane ffprobe (wynik cache 5 min); testowy wzor nie ma."""
    if not _cam(n // 100):
        return False
    if n in _AUD and time.time() - _AUD[n][0] < 300:
        return _AUD[n][1]
    r = _probe_audio(n)
    _AUD[n] = (time.time(), r)
    return r


def _probe_audio(n):
    pre, _ = _src_args(n)
    try:
        p = subprocess.run(["ffprobe", "-v", "error", *pre, "-select_streams", "a", "-show_entries", "stream=codec_name", "-of", "csv=p=0"],
                           capture_output=True, timeout=25)
        return bool(p.stdout.strip())
    except Exception:
        return False


def _start(n):
    """Uruchom ffmpeg -> RTP na lokalne UDP (wideo, opcjonalnie audio PCMU); zwraca (proc, [udp_video, udp_audio|None], sdp)."""
    us = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); us.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20); us.bind(("127.0.0.1", 0)); us.settimeout(15)
    port = us.getsockname()[1]
    ua = None
    sdpf = tempfile.mktemp(suffix=".sdp")
    pre, enc = _src_args(n)
    cmd = [FFMPEG, "-loglevel", "error", *pre, "-map", "0:v:0", *enc, "-bsf:v", "dump_extra=freq=keyframe", "-f", "rtp", "-payload_type", "96",
           "-sdp_file", sdpf, f"rtp://127.0.0.1:{port}"]
    if _has_audio(n):
        ua = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); ua.bind(("127.0.0.1", 0)); ua.settimeout(15)
        cmd += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "48k", "-ar", "16000", "-ac", "1", "-f", "rtp", "-payload_type", "97",
                "-sdp_file", sdpf + ".a", f"rtp://127.0.0.1:{ua.getsockname()[1]}"]
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL)
    wf = sdpf + ".a" if ua else sdpf   # ffmpeg zapisuje wspolny SDP (wideo+audio) tylko do ostatniego -sdp_file
    for _ in range(250):
        if os.path.exists(wf) and os.path.getsize(wf) > 20: break
        time.sleep(0.1)
    sdp = open(wf).read() if os.path.exists(wf) else ""
    asdp = sdp
    for f in (sdpf, sdpf + ".a"):
        try: os.unlink(f)
        except OSError: pass
    sdp = re.sub(r"m=video \d+", "m=video 0", sdp).replace("\n", "\r\n").replace("\r\r\n", "\r\n")
    sdp = re.sub(r"c=IN IP4 .*\r\n", "c=IN IP4 0.0.0.0\r\n", sdp)
    k = sdp.find("m=audio")
    if k >= 0:
        sdp = sdp[:k]
    sdp += "a=control:track0\r\n"
    if ua:
        k = asdp.find("m=audio")
        a = asdp[k:].replace("\n", "\r\n").replace("\r\r\n", "\r\n") if k >= 0 else ""
        a = re.sub(r"m=audio \d+", "m=audio 0", a)
        a = re.sub(r"c=IN IP4 .*\r\n", "", a)
        sdp += a + "a=control:track1\r\n"
    return p, [us, ua], sdp


def native(n):
    return bool(os.environ.get("RELAY")) and bool(_cam(n // 100))


def _sdp(audio, codec="h265"):
    video = "H265" if codec == "h265" else "H264"
    s = ("v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=NVR\r\nc=IN IP4 0.0.0.0\r\nt=0 0\r\n"
         "m=video 0 RTP/AVP 96\r\n" + ("a=rtpmap:96 %s/90000\r\na=control:track0\r\n" % video))
    if codec == "h264":
        s = s.replace("a=control:track0\r\n", "a=fmtp:96 packetization-mode=1\r\na=control:track0\r\n")
    if audio:
        s += ("m=audio 0 RTP/AVP 97\r\na=rtpmap:97 MPEG4-GENERIC/16000/1\r\n"
              "a=fmtp:97 profile-level-id=1;mode=AAC-hbr;sizelength=13;indexlength=3;indexdeltalength=3;config=1408\r\na=control:track1\r\n")
    return s


def _Q():
    return queue.Queue(maxsize=60000)


def _rd(u, track, qq):
    """Osobny watek czyta UDP z ffmpeg bez przerwy (duzy bufor), zeby wolny klient TCP nie powodowal strat pakietow."""
    try:
        u.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
    except OSError:
        pass
    u.settimeout(None)
    try:
        while True:
            pk = u.recvfrom(65536)[0]
            if 200 <= pk[1] <= 204: continue
            try: qq.put_nowait((track, pk))
            except queue.Full: pass
    except OSError:
        try: qq.put_nowait(None)
        except queue.Full: pass


def serve(sock, req=b""):
    proc = us = qq = None
    chans = {}
    n = 101; sdp = ""; session = "PoC12345"
    try:
        while True:
            while b"\r\n\r\n" not in req:
                c = sock.recv(4096)
                if not c: return
                req += c
            head, _, req = req.partition(b"\r\n\r\n")
            lines = head.decode(errors="replace").split("\r\n")
            meth, url = lines[0].split()[:2]
            h = {l.split(":", 1)[0].lower(): l.split(":", 1)[1].strip() for l in lines[1:] if ":" in l}
            cseq = h.get("cseq", "0")
            m = re.search(r"/Streaming/[Cc]hannels/(\d+)", url)
            if m:     # numer kanalu klienta (1..N po kolei wsrod aktywnych) -> id kamery
                import cams; ch, sub = divmod(int(m.group(1)), 100); n = (cams.cid_of(ch) or 0) * 100 + sub
            body, extra, code = "", "", "200 OK"
            if meth == "OPTIONS":
                extra = "Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN, GET_PARAMETER\r\n"
            elif meth == "DESCRIBE":
                if native(n):
                    sdp = _sdp(_has_audio(n), _probe_codec(n))
                elif proc is None:
                    proc, us, sdp = _start(n)
                    qq = _Q()
                    for i, u in enumerate(us):
                        if u: threading.Thread(target=_rd, args=(u, i, qq), daemon=True).start()
                body = sdp; extra = f"Content-Type: application/sdp\r\nContent-Base: {url.rstrip('/')}/\r\n"
            elif meth == "SETUP":
                t = h.get("transport", "")
                if "TCP" not in t.upper():
                    code = "461 Unsupported Transport"
                else:
                    mi = re.search(r"interleaved=(\d+)", t)
                    track = 1 if url.rstrip("/").endswith("track1") else 0
                    ch = int(mi.group(1)) if mi else 2 * track
                    chans[track] = ch
                    extra = f"Transport: RTP/AVP/TCP;unicast;interleaved={ch}-{ch+1}\r\nSession: {session}\r\n"
            elif meth == "PLAY":
                extra = f"Session: {session}\r\nRange: npt=0.000-\r\n"
            r = f"RTSP/1.0 {code}\r\nCSeq: {cseq}\r\n{extra}" + (f"Content-Length: {len(body)}\r\n" if body else "") + "\r\n" + body
            sock.sendall(r.encode())
            if meth == "TEARDOWN": return
            if meth == "PLAY" and native(n):
                sock.settimeout(None)
                lock = threading.Lock()
                threading.Thread(target=_drain, args=(sock,), daemon=True).start()
                dead = []

                def emit(tr, pk):
                    if tr not in chans: return
                    with lock:
                        try: sock.sendall(bytes([36, chans[tr]]) + struct.pack(">H", len(pk)) + pk)
                        except OSError: dead.append(1); raise
                import tsrtp
                try:
                    tsrtp.run(f"{os.environ['RELAY'].rstrip('/')}/s/{n}", emit, stop=lambda: bool(dead))
                except Exception:
                    pass
                return
            if meth == "PLAY" and us:
                sock.settimeout(None)
                lock = threading.Lock()
                threading.Thread(target=_drain, args=(sock,), daemon=True).start()
                started = False; pend = []
                try:
                    while True:
                        it = qq.get()
                        if it is None: break
                        tr, pk = it
                        if tr not in chans: continue
                        if not started:
                            if tr != 0 or len(pk) < 14: continue
                            t = (pk[12] >> 1) & 0x3f
                            if t in (32, 33, 34, 48):
                                pend.append(pk); continue
                            ft = (pk[14] & 0x3f) if t == 49 else t
                            if not (pend and 16 <= ft <= 21): pend = []; continue
                            started = True
                            with lock:
                                for q in pend + [pk]:
                                    sock.sendall(bytes([36, chans[0]]) + struct.pack(">H", len(q)) + q)
                            continue
                        with lock:
                            sock.sendall(bytes([36, chans[tr]]) + struct.pack(">H", len(pk)) + pk)
                except OSError:
                    pass
                return
    except (OSError, ValueError, IndexError):
        pass
    finally:
        if proc: proc.kill()
        for u in (us or []):
            if u: u.close()


DRAINS = {}   # id(sock) -> [watki _drain]; wlasciciel gniazda (ws_stream.handle) czeka na nie przed close()


def reg_drain(sock):
    DRAINS.setdefault(id(sock), []).append(threading.current_thread())


def release(sock):
    """Zamyka gniazdo (takze TLS) dopiero gdy zadne _drain go nie uzywa. Gniazdo zamkniete w innym watku, gdy OpenSSL jeszcze pisze,
    powodowalo zapis do ponownie uzytego fd (v3.42: TLS close_notify w naglowku nvr.db)."""
    try: socket.socket.shutdown(sock, socket.SHUT_RDWR)   # shutdown jadra (nie SSL): budzi recv/send, fd zostaje wazny
    except OSError: pass
    for t in DRAINS.pop(id(sock), []):
        if t is not threading.current_thread(): t.join(3)
    sock.close()


def _drain(sock):
    reg_drain(sock)
    try:
        while sock.recv(4096): pass
    except OSError:
        pass
    try: socket.socket.shutdown(sock, socket.SHUT_RDWR)   # nie close(): zamyka wlasciciel (release)
    except OSError: pass
