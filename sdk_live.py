"""Zywy podglad dla portu 8000 (0x30000): H.265 z kamery (ffmpeg -c copy) -> pakiety jak w strumieniu IMKH
(ramka '03 00 LL LL' + naglowek RTP + payload H.265, SSRC 55667788, padding do 4 B).
Kamera H.264: domyslnie transkodowana do H.265; ustawienie w panelu sdk_h264_passthrough (EKSPERYMENTALNE) wysyla natywne H.264."""
import os, sys, json, struct, subprocess, time, threading
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from urllib.parse import quote

MAXPKT = 1380
SSRC = bytes.fromhex("55667788")


def rtsp_url(cam, sub=True):
    n = cam["id"] * 100 + (2 if sub else 1)
    import cams
    return cams.rtsp_url(cam, n)


def nals(read):
    """Generator NAL-i z Annex-B (read(n) -> bytes)."""
    buf = b""
    while True:
        d = read(65536)
        if not d: break
        buf += d
        pos = []; i = buf.find(b"\x00\x00\x01")
        while i >= 0:
            pos.append(i); i = buf.find(b"\x00\x00\x01", i + 3)
        for a, b in zip(pos, pos[1:]):
            n = buf[a + 3:b].rstrip(b"\x00")
            if n: yield n
        if pos: buf = buf[pos[-1]:]
        elif len(buf) > 4000000: buf = b""
    if buf.startswith(b"\x00\x00\x01") and len(buf) > 3: yield buf[3:].rstrip(b"\x00")


class Packer:
    def __init__(self, codec="h265"):
        self.seq = 0x1000; self.ts0 = None; self.codec = codec

    def _pkt(self, ts, marker, payload):
        pad = (-(4 + 12 + len(payload))) % 4
        if pad:
            payload = payload + b"\x00" * (pad - 1) + bytes([pad])
        hdr = bytes([0x80 | (0x20 if pad else 0), 0x60 | (0x80 if marker else 0)]) + struct.pack(">HI", self.seq & 0xffff, ts) + SSRC
        self.seq += 1
        body = hdr + payload
        return b"\x03\x00" + struct.pack("<H", 4 + len(body)) + body

    def meta(self, ts, payload):
        hdr = bytes([0x90, 0xf0]) + struct.pack(">HI", self.seq & 0xffff, ts) + SSRC
        self.seq += 1
        body = hdr + payload
        return b"\x03\x00" + struct.pack("<H", 4 + len(body)) + body

    def audio(self, ts, payload):
        pad = (-(4 + 12 + len(payload))) % 4
        if pad: payload = payload + b"\x00" * (pad - 1) + bytes([pad])
        hdr = bytes([0x80 | (0x20 if pad else 0), AUDIO_PT]) + struct.pack(">HI", self.seq & 0xffff, ts) + SSRC
        self.seq += 1
        body = hdr + payload
        return b"\x03\x00" + struct.pack("<H", 4 + len(body)) + body

    def nal(self, n, ts, last):
        room = MAXPKT - 4 - 12 - 4
        if len(n) <= room:
            return [self._pkt(ts, last, n)]
        if self.codec == "h264":
            t = n[0] & 0x3f
            hdr = bytes([n[0] & 0xe0 | 28])
            body = n[1:]
            out = []
            pos = 0
            step = room - 2
            first = True
            while pos < len(body):
                ch = body[pos:pos + step]
                pos += len(ch)
                end = pos >= len(body)
                fu = t | (0x80 if first else 0) | (0x40 if end else 0)
                out.append(self._pkt(ts, last and end, hdr + bytes([fu]) + ch))
                first = False
            return out
        t = (n[0] >> 1) & 0x3f; ind = bytes([(n[0] & 0x81) | (49 << 1), n[1]])
        out = []; body = n[2:]; pos = 0; first = True
        step = room - 3
        while pos < len(body):
            ch = body[pos:pos + step]; pos += len(ch); end = pos >= len(body)
            fh = (0x80 | t) if first else ((0x40 if end else 0) | ((t << 1) & 0x3f))
            out.append(self._pkt(ts, last and end, ind + bytes([fh]) + ch)); first = False
        return out


AUDIO_PT = int(os.environ.get("SDK_AUDIO_PT", "0"))        # 0 = PCMU (G.711 u-law, 8 kHz)
AUDIO_ON = os.environ.get("SDK_AUDIO", "1") != "0"


class AudioTap:
    """ffmpeg: AAC z relaya -> G.711 u-law 8 kHz mono, 160 B (20 ms) ramki w kolejce; tempo wg zegara."""
    def __init__(self, cam, stop):
        import collections
        self.q = collections.deque(maxlen=500); self.stop = stop
        n = cam["id"] * 100 + 2
        self.cmd = [os.environ.get("FFMPEG", "ffmpeg"), "-loglevel", "error", "-f", "mpegts", "-i",
                    "%s/s/%d" % (os.environ.get("RELAY", "").rstrip("/"), n),
                    "-vn", "-c:a", "pcm_mulaw", "-ar", "8000", "-ac", "1", "-f", "mulaw", "-"]
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        p = subprocess.Popen(self.cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        t0 = None; n = 0
        try:
            while not self.stop.is_set():
                d = p.stdout.read(160)
                if len(d) < 160: break
                now = time.monotonic()
                if t0 is None: t0 = now
                w = t0 + n * 0.02 - now
                if w > 0: time.sleep(w)
                elif w < -1: t0 = now; n = 0
                self.q.append((n, d)); n += 1
        except Exception: pass
        finally:
            try: p.kill()
            except OSError: pass

    def drain(self):
        out = []
        while self.q:
            try: out.append(self.q.popleft())
            except IndexError: break
        return out


def source(cam, stop):
    for pkts, _key in frames(cam, stop):
        yield from pkts


_CODECS = {}
_H264 = set()     # url-e z H.264 (po pierwszym wykryciu): od razu transkodujemy do H.265


def passthrough_enabled():
    import serversettings
    return serversettings.sdk_h264_passthrough()


def sdk_video_codec_field(codec):
    """Pole kodeka (little-endian) w naglowku IMKH: H.265 = 5, H.264 = 1."""
    return {"h264": b"\x01\x00", "h265": b"\x05\x00"}[codec]


def source_codec(cam, sub=True):
    """Kodek relaya (ffprobe, cache 300 s); wolane tylko gdy wlaczony passthrough."""
    n = cam["id"] * 100 + (2 if sub else 1)
    url = "%s/s/%d" % (os.environ.get("RELAY", "").rstrip("/"), n)
    cached = _CODECS.get(url)
    if cached and time.monotonic() - cached[0] < 300:
        return cached[1]
    p = subprocess.run([os.environ.get("FFPROBE", "ffprobe"), "-v", "error", "-probesize", "200000",
                        "-analyzeduration", "1000000", url, "-select_streams", "v:0",
                        "-show_entries", "stream=codec_name", "-of", "json"],
                       capture_output=True, text=True, timeout=20)
    if p.returncode:
        raise RuntimeError("ffprobe: %s" % p.stderr.strip())
    streams = json.loads(p.stdout).get("streams", [])
    name = streams[0].get("codec_name", "").lower() if streams else ""
    codec = "h264" if name == "h264" else "h265" if name in ("hevc", "h265") else None
    if codec is None:
        raise RuntimeError("nieobslugiwany kodek %s" % (name or "unknown"))
    _CODECS[url] = (time.monotonic(), codec)
    return codec


def native_h264(cam, sub=True):
    """True tylko gdy passthrough wlaczony w panelu ORAZ kamera nadaje H.264. Przy bledzie sondy -> False (transkodowanie)."""
    if not passthrough_enabled(): return False
    try:
        return source_codec(cam, sub) == "h264"
    except Exception as e:
        print("sdk_live: kamera %s sonda kodeka nieudana (%s) - zostaje transkodowanie" % (cam["id"], e), flush=True)
        return False


def _video(cam, url, stop, native=False):
    """(kodek, pts, es). native: H.264 bez zmian; inaczej H.265 z relaya, a kamera H.264 -> ffmpeg libx265 (klient SDK/IMKH)."""
    import tsrtp
    if native:
        for pts, es in tsrtp.video_aus(url, stop.is_set, detect_h264=False):
            yield "h264", pts, es
        return
    if url not in _H264:
        try:
            for pts, es in tsrtp.video_aus(url, stop.is_set):
                yield "h265", pts, es
            return
        except tsrtp.H264Source:
            _H264.add(url)
            print("sdk_live: kamera %s nadaje H.264 - transkoduje do H.265 (libx265) dla klienta SDK" % cam["id"], flush=True)
    p = subprocess.Popen([os.environ.get("FFMPEG", "ffmpeg"), "-loglevel", "error", "-f", "mpegts", "-i", url, "-an",
                          "-c:v", "libx265", "-preset", "ultrafast", "-tune", "zerolatency", "-pix_fmt", "yuv420p",
                          "-x265-params", "bframes=0:open-gop=0:no-info=1:keyint=40:min-keyint=40:repeat-headers=1:log-level=error",
                          "-f", "mpegts", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        for pts, es in tsrtp.video_aus(url, stop.is_set, opener=lambda: p.stdout):
            yield "h265", pts, es
    finally:
        try: p.kill()
        except OSError: pass


def frames(cam, stop, sub=True):
    """Generator (lista pakietow jednej ramki, czy_klucz) z relaya: demuks TS w Pythonie, znaczniki RTP z PTS kamery,
    wysylka w tempie PTS (ffmpeg -> pipe dawal serie klatek z tym samym czasem => klatkowanie)."""
    import tsrtp
    n = cam["id"] * 100 + (2 if sub else 1)
    base_url = os.environ.get("RELAY", "").rstrip("/")
    if not base_url: raise RuntimeError("RELAY wymagane")
    pk = None; native = native_h264(cam, sub); started = False; t_open = time.monotonic(); nfr = 0
    tap = AudioTap(cam, stop) if AUDIO_ON else None
    base = [None, 0, 0]       # monotonic0, pts0, ts0
    try:
        url = "%s/s/%d" % (base_url, n)
        for c, pts, es in _video(cam, url, stop, native):
            if stop.is_set(): return
            if pk is None or pk.codec != c:
                pk = Packer(c)
            nl = tsrtp.split_nals(es)
            if c == "h265":
                nl = [x for x in nl if ((x[0] >> 1) & 0x3F) != 35]
            if not nl: continue
            key = any((x[0] & 0x1F) == 5 for x in nl) if c == "h264" else any(((x[0] >> 1) & 0x3F) in (32, 16, 17, 18, 19, 20, 21) for x in nl)
            if not started:
                if not key: continue
                started = True
                print("sdk_live: kamera %s pierwsza klatka kluczowa po %.1f s (%s)" % (cam["id"], time.monotonic() - t_open, url), flush=True)
            nfr += 1
            now = time.monotonic()
            if base[0] is None: base[0], base[1], base[2] = now, pts, pts
            d = base[0] + ((pts - base[1]) & 0x1FFFFFFFF) / 90000 - now
            if d > 1.0 or d < -2.0: base[0], base[1] = now, pts
            elif d > 0: time.sleep(d)
            pkts, k = _emit(pk, nl, ((pts - base[2]) & 0x1FFFFFFFF) & 0xffffffff, key)
            if tap:
                au = [pk.audio((n_ * 160) & 0xffffffff, d_) for n_, d_ in tap.drain()]
                pkts = au + pkts
            yield pkts, k
        if not started:
            print("sdk_live: kamera %s - zrodlo %s zakonczylo sie bez klatki kluczowej H.265 (brak obrazu dla klienta)" % (cam["id"], url), flush=True)
    except Exception as e:
        print("sdk_live: kamera %s blad zrodla: %r (klatek: %d)" % (cam["id"], e, nfr), flush=True)
        return


try:
    META = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sdk_meta.json")))
    META = {k: [bytes.fromhex(x) for x in v] for k, v in META.items()}
except (OSError, ValueError):
    META = {"pre": [], "post": []}
if os.environ.get("SDK_META", "1") == "0": META = {"pre": [], "post": []}


def _emit(pk, cur, ts, key):
    out = []
    if key and pk.codec == "h265":
        for m in META["pre"]: out.append(pk.meta(ts, m))
    for i, n in enumerate(cur):
        last = i == len(cur) - 1
        out.extend(pk.nal(n, ts, last and ((n[0] >> 1) & 0x3f) < 32))
    if key and pk.codec == "h265":
        for m in META["post"]: out.append(pk.meta(ts, m))
    return out, key


# --- wspolny strumien: jeden ffmpeg na kamere, rozdawany wielu klientom ---
import threading, queue

LINGER = float(os.environ.get("SDK_LINGER", "15"))   # s: ile trzymac polaczenie z kamera po odejsciu ostatniego klienta


class Hub:
    def __init__(self, cam, sub=True):
        self.cam = cam; self.sub = sub; self.lock = threading.Lock(); self.subs = set()
        self.gop = []            # grupy pakietow od ostatniej klatki kluczowej
        self.running = False; self.idle_since = None

    def _run(self):
        try:
            while True:
                stop = threading.Event()
                with self.lock:
                    if not self.subs and self.idle_since and time.time() - self.idle_since > LINGER:
                        self.running = False; self.gop = []; return
                for grp, key in frames(self.cam, stop, self.sub):
                    with self.lock:
                        if key or len(self.gop) > 300: self.gop = []
                        self.gop.append(grp)
                        for q in list(self.subs):
                            try: q.put_nowait(grp)
                            except queue.Full: self.subs.discard(q)
                    if self.idle_expired():
                        stop.set(); break
                time.sleep(1)     # ffmpeg padl / koniec - sprobuj ponownie jesli ktos jest
        finally:
            with self.lock: self.running = False

    def idle_expired(self):
        with self.lock:
            if self.subs:
                self.idle_since = None; return False
            if self.idle_since is None: self.idle_since = time.time()
            return time.time() - self.idle_since > LINGER

    def subscribe(self):
        q = queue.Queue(maxsize=2000)
        with self.lock:
            for g in self.gop: q.put_nowait(g)    # od ostatniej klatki kluczowej - bez czekania
            self.subs.add(q); self.idle_since = None
            if not self.running:
                self.running = True
                threading.Thread(target=self._run, daemon=True).start()
        return q

    def unsubscribe(self, q):
        with self.lock:
            self.subs.discard(q)
            if not self.subs: self.idle_since = time.time()


HUBS = {}
_HL = threading.Lock()


def shared(cam, stop, sub=True):
    """Generator pakietow dla jednego klienta ze wspolnego ffmpeg-a kamery."""
    with _HL:
        key = (cam["id"], bool(sub))
        h = HUBS.get(key)
        if h is None or (h.cam.get("ip"), h.cam.get("user"), h.cam.get("password")) != (cam["ip"], cam["user"], cam["password"]):
            h = HUBS[key] = Hub(cam, bool(sub))
    q = h.subscribe()
    try:
        while not stop.is_set():
            try: g = q.get(timeout=1)
            except queue.Empty:
                with h.lock:
                    if q not in h.subs: return      # odrzucony (wolny klient)
                continue
            for p in g: yield p
    finally:
        h.unsubscribe(q)
