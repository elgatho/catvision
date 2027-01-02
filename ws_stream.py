"""WebSocket live-view (jsVideoPlugin, protokol 'DirectDeviceCustom' 0.1) z testowym strumieniem FFmpeg.
Klient: ws://host:7681/<kanał*100+strumień>?version=0.1&cipherSuites=0&sessionID=..
Klient po otwarciu wysyła 44B playCmd; serwer odpowiada 40B nagłówkiem 'IMKH' i dalej strumieniem PS."""
import socket, threading, struct, hashlib, base64, subprocess, sys, os, time, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from codecstr import codec_from_probe as _codec_from_probe


def _drain(sock):
    import rtsp; rtsp.reg_drain(sock)
    try:
        for _ in iter(int, 1):
            ws_recv(sock)
    except (EOFError, OSError):
        pass

FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
HDR_SYSTEM = int(os.environ.get("HDR_SYSTEM", "2"))   # 2=MPEG2-PS (do ustalenia empirycznie)
HDR_VIDEO = int(os.environ.get("HDR_VIDEO", "1"))      # 1=H.264


RTP = os.environ.get("RTP", "0") == "1"
VID_BE = os.environ.get("VID_BE", "0") == "1"


def media_header():
    h = bytearray(40)
    h[0:4] = b"IMKH"
    struct.pack_into("<HHH", h, 4, 0x0101, 0x0000, HDR_SYSTEM)
    struct.pack_into(">H" if VID_BE else "<H", h, 10, HDR_VIDEO)
    return bytes(h)


def ws_send(sock, data, op=2):
    n = len(data)
    hd = bytes([0x80 | op])
    hd += bytes([n]) if n < 126 else (b"\x7e" + struct.pack(">H", n) if n < 65536 else b"\x7f" + struct.pack(">Q", n))
    sock.sendall(hd + data)


def ws_recv(sock):
    def rd(n):
        b = b""
        while len(b) < n:
            c = sock.recv(n - len(b))
            if not c:
                raise EOFError
            b += c
        return b
    b1, b2 = rd(2)
    op, n = b1 & 15, b2 & 127
    if n == 126: n = struct.unpack(">H", rd(2))[0]
    elif n == 127: n = struct.unpack(">Q", rd(8))[0]
    mask = rd(4) if b2 & 128 else None
    d = rd(n)
    if mask: d = bytes(x ^ mask[i & 3] for i, x in enumerate(d))
    return op, d


def test_source(ch, stream):
    w, h = (1280, 720) if stream == 1 else (640, 360)
    txt = f"cam {ch} stream {stream}"
    return [FFMPEG, "-loglevel", "error", "-re", "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate=25",
            "-vf", f"drawtext=text='{txt} %{{localtime}}':x=10:y=10:fontsize=24:fontcolor=white:box=1:boxcolor=black@0.5"
            if os.environ.get("DRAWTEXT") else "null",
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency", "-profile:v", "baseline",
            "-g", "25", "-bf", "0", "-an", "-f", "mpeg", "-"]


def _segment_has_audio(path):
    ffprobe = os.environ.get("FFPROBE", "ffprobe")
    try:
        probe = subprocess.run([ffprobe, "-v", "error", "-select_streams", "a:0",
                                "-show_entries", "stream=index", "-of", "json", path],
                               capture_output=True, text=True, timeout=25)
        if probe.returncode:
            raise RuntimeError("ffprobe failed: %s" % probe.stderr.strip())
        return bool(json.loads(probe.stdout).get("streams"))
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as e:
        print("WS playback audio probe failed; disabling audio: %s" % e, flush=True)
        return False


def _audio_filter(speed):
    filters = ["aresample=async=1:first_pts=0"]
    while speed > 2.0:
        filters.append("atempo=2")
        speed /= 2.0
    while speed < 0.5:
        filters.append("atempo=0.5")
        speed /= 0.5
    if abs(speed - 1.0) > 1e-9:
        filters.append("atempo=%g" % speed)
    return ",".join(filters)


def stream_rtp(sock, ch, st):
    us = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); us.bind(("127.0.0.1", 0)); port = us.getsockname()[1]
    cmd = test_source(ch, st)[:-3] + ["-bsf:v", "dump_extra=freq=keyframe", "-f", "rtp", "-payload_type", "96", f"rtp://127.0.0.1:{port}"]
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL)
    try:
        n = 0
        while True:
            pk = us.recvfrom(65536)[0]
            if len(pk) > 1 and (pk[1] & 0x7f) == 72 + 0 or pk[0] >> 6 != 2: continue
            if 200 <= pk[1] <= 204: continue        # RTCP
            ws_send(sock, pk); n += 1
    finally:
        p.kill()


def real_cam(ch):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import cams
    c = cams.get_cam(ch)
    return c if c and c.get("ip") and c.get("user") and c.get("enabled", 1) else None


def stream_playback(sock, n, start, speed=1.0, transcode=True, aud=False):
    import tempfile
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import playback
    ch = n // 100
    t0 = playback.parse_ts(start)
    segs = playback._rows(ch, t0, t0 + 86400)
    if not segs:
        ws_send(sock, b"", 8); return
    off = max(0.0, t0 - segs[0][1])
    # The concat demuxer exposes the first segment's stream layout.
    aud = aud and _segment_has_audio(segs[0][0])
    native = not transcode and speed == 1.0
    video_codec = "avc1.42C028"
    if native:
        ffprobe = os.environ.get("FFPROBE", "ffprobe")
        try:
            probe = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_data",
                                    "-show_entries", "stream=codec_name,extradata", "-of", "json", segs[0][0]],
                                   capture_output=True, text=True, timeout=25)
            if probe.returncode:
                raise RuntimeError("ffprobe failed: %s" % probe.stderr.strip())
            video_codec = _codec_from_probe(probe.stdout)
        except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as e:
            print("ws_stream playback passthrough unavailable; transcoding: %s" % e, flush=True)
            native = False

    lst = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
    for i, (pth, *_) in enumerate(segs):
        lst.write("file '%s'\n" % pth.replace("'", "'\\''"))
        if i == 0 and off > 0: lst.write("inpoint %.2f\n" % off)   # nie "-ss" przy concat: dekoder startuje bez klatki odniesienia (szary obraz, #22)
    lst.close()
    audio_map = ["-map", "0:a:0?"] if aud else []
    audio_enc = ["-af", _audio_filter(speed), "-c:a", "aac", "-ar", "16000", "-ac", "1", "-b:a", "32k"] if aud else ["-an"]
    cmd = [FFMPEG, "-loglevel", "error", "-readrate", "%g" % speed, "-flags", "-output_corrupt", "-f", "concat", "-safe", "0", "-i", lst.name, "-map", "0:v:0", *audio_map]
    if native:
        tag = "hvc1" if video_codec.startswith("hvc1.") else "avc1"
        cmd += ["-c:v", "copy", "-tag:v", tag, *audio_enc]
    else:
        cmd += ["-vf", "scale='min(1280,iw)':-2" + (",setpts=PTS/%g" % speed if speed != 1 else ""),
                "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                "-profile:v", "baseline", "-level", "4.0", "-g", "40", "-bf", "0", "-pix_fmt", "yuv420p", *audio_enc]
    cmd += ["-movflags", "frag_keyframe+empty_moov+default_base_moof", "-frag_duration", "100000", "-flush_packets", "1", "-f", "mp4", "-"]
    p = None
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        ws_send(sock, (video_codec + (",mp4a.40.2" if aud else "")).encode(), 1)
        threading.Thread(target=_drain, args=(sock,), daemon=True).start()
        while True:
            d = p.stdout.read1(65536)
            if not d: break
            ws_send(sock, d)
        ws_send(sock, b"", 8)
    finally:
        if p:
            p.kill()
        os.unlink(lst.name)


def stream_fmp4(sock, path):
    n = int(path.strip("/").split("?")[0] or 101); ch, st = divmod(n, 100)
    from urllib.parse import parse_qs, urlparse
    q = parse_qs(urlparse(path).query)
    aud = q.get("audio", ["0"])[0] == "1"
    transcode = q.get("transcode", ["0"])[0] == "1"
    if q.get("start"):
        try: sp = max(0.5, min(8.0, float(q.get("speed", ["1"])[0])))
        except ValueError: sp = 1.0
        return stream_playback(sock, n, q["start"][0], sp, transcode, aud)
    cam = real_cam(ch)
    if cam:
        from urllib.parse import quote
        import camsrc
        pre = camsrc.input_args(cam, n)
        audio_map = ["-map", "0:a:0?"] if aud else []
        audio_enc = ["-af", "aresample=async=1:first_pts=0", "-c:a", "aac", "-ar", "16000", "-ac", "1", "-b:a", "32k"] if aud else ["-an"]
        codec = None
        if not transcode:   # passthrough; kazda porazka probe => cicho wracamy do transkodowania (klient dostanie avc1)
            try:
                ffprobe = os.environ.get("FFPROBE", "ffprobe")
                probe = subprocess.run([ffprobe, "-v", "error", *pre, "-select_streams", "v:0", "-show_data",
                                        "-show_entries", "stream=codec_name,extradata", "-of", "json"],
                                       capture_output=True, text=True, timeout=25)
                if probe.returncode:
                    raise RuntimeError("ffprobe failed: %s" % probe.stderr.strip())
                codec = _codec_from_probe(probe.stdout)
            except Exception as ex:
                print("WS fmp4 passthrough niedostepny (%r) - transkodowanie" % ex, flush=True)
        if codec:
            tag = ["-tag:v", "hvc1"] if codec.startswith("hvc1") else []   # Safari/MSE wymaga hvc1 (ffmpeg domyslnie daje hev1)
            src = [FFMPEG, "-loglevel", "error", "-flags", "-output_corrupt", *pre,
                   "-map", "0:v:0", *audio_map, *audio_enc, "-c:v", "copy", *tag]
        else:
            w = 1920 if st == 1 else 1280
            codec = "avc1.42C028"
            src = [FFMPEG, "-loglevel", "error", "-flags", "-output_corrupt", *pre,
                   "-map", "0:v:0", *audio_map, *audio_enc,
                   "-vf", f"scale='min({w},iw)':-2", "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                   "-profile:v", "baseline", "-level", "4.0", "-g", "40", "-bf", "0", "-pix_fmt", "yuv420p"]
    else:
        src = test_source(ch, st)[:-3]
    p = subprocess.Popen(src + ["-movflags", "frag_keyframe+empty_moov+default_base_moof",
                                "-frag_duration", "100000", "-flush_packets", "1", "-f", "mp4", "-"], stdout=subprocess.PIPE)   # fragment co ~100 ms (nie co GOP – dawalo paczki co kilka s)
    video_codec = codec if cam else "avc1.42C01F"
    ws_send(sock, (video_codec + (",mp4a.40.2" if aud else "")).encode(), 1)
    threading.Thread(target=_drain, args=(sock,), daemon=True).start()
    try:
        while True:
            d = p.stdout.read1(65536)
            if not d: break
            ws_send(sock, d)
    finally:
        p.kill()


def handle(sock, addr):
    try:
        req = b""
        while b"\r\n\r\n" not in req:
            c = sock.recv(4096)
            if not c: return
            req += c
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import rtsp
        if req.startswith(rtsp.METHODS):
            return rtsp.serve(sock, req)
        lines = req.decode(errors="replace").split("\r\n")
        path = lines[0].split()[1]
        hdrs = {l.split(":", 1)[0].lower(): l.split(":", 1)[1].strip() for l in lines[1:] if ":" in l}
        key = hdrs.get("sec-websocket-key")
        if not key:
            sock.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n"); return
        acc = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        sock.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                      f"Sec-WebSocket-Accept: {acc}\r\n\r\n").encode())
        print("WS open", addr, path, flush=True)
        import json
        if "fmp4=1" in path:
            return stream_fmp4(sock, path)
        if "sessionID=" in path and "sessionID=&" not in path:     # tryb JSON 'DirectDevice'
            ws_send(sock, json.dumps({"version": "0.2", "cipherSuite": "1"}).encode(), 1)
            while True:
                op, cmd = ws_recv(sock)
                print("WS rx op", op, cmd[:200], flush=True)
                if op == 8: return
                if op == 1: break
            req = json.loads(cmd)
            u = req.get("url", "live://x/1/0").split("/")
            ch, st = int(u[-2]), int(u[-1]) + 1
            sdp = "v=0\r\nm=video 0 RTP/AVP 96\r\na=fmtp:96 MEDIAINFO=" + media_header().hex().upper() + "\r\n"
            ws_send(sock, json.dumps({"sequence": 0, "statusString": "OK", "sdp": sdp}).encode(), 1)
        else:
            while True:
                op, cmd = ws_recv(sock)
                if op == 8: return
                if op == 2: break
            ch, st = cmd[35], cmd[39]
            if cmd[13] == 19: ch -= 1
            ws_send(sock, media_header())
        if RTP: return stream_rtp(sock, ch, st)
        p = subprocess.Popen(test_source(ch, st), stdout=subprocess.PIPE)
        threading.Thread(target=_drain, args=(sock,), daemon=True).start()
        try:
            first = int(os.environ.get("FIRST", "131072"))
            while True:
                d = p.stdout.read(first); first = 8192
                if d and len(d) < 8192: d += p.stdout.read(8192 - len(d))
                if not d: break
                ws_send(sock, d)
        finally:
            p.kill()
    except Exception as e:
        print("WS end", addr, repr(e), flush=True)
    finally:
        import rtsp; rtsp.release(sock)


def serve(port=7681):
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", port)); s.listen(16)
    print("WS listening", port, flush=True)
    try:
        import tls
        ctx = tls.context(); tport = int(os.environ.get("WSS_PORT", "7682"))
        st = socket.socket(); st.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        st.bind(("0.0.0.0", tport)); st.listen(16)

        def tl():
            while True:
                c, a = st.accept()
                threading.Thread(target=lambda c=c, a=a: handle(tls.wrap(ctx, c), a), daemon=True).start()
        threading.Thread(target=tl, daemon=True).start()
        print("WSS listening", tport, flush=True)
    except Exception as ex:
        print("WSS wylaczone:", ex, flush=True)
    while True:
        c, a = s.accept()
        threading.Thread(target=handle, args=(c, a), daemon=True).start()


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 7681)
